/*
 * writegate_symbol.c — zero-cooperation symbol-level write gate.
 *
 * Path leases still fail at open with EACCES. Symbol leases use copy-on-write:
 * the writer receives a same-directory shadow fd, and close/rename runs a real
 * AST differ before atomically committing. A refused close can be ignored by the
 * caller without changing the original target.
 *
 * Limitations shared with the path gate: raw syscalls, static binaries and hard
 * links bypass LD_PRELOAD. dup/dup2 and fork-shared descriptors use a shared
 * reference count; SIGKILL still requires the external conservative reaper.
 */
#define _GNU_SOURCE
#include <limits.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/time.h>
#include <arpa/inet.h>
#include <stdint.h>
#include <dirent.h>

#ifndef SYMBOL_DIFF_PATH
#define SYMBOL_DIFF_PATH "/home/user/Doubao/chats/38458499645828354/experiments/cfs/symbol/symbol_diff.py"
#endif

#define MAX_SHADOWS 128
#define MAX_FD_TRACK 65536
#define PATHBUF (PATH_MAX + 64)
#define SYM_BUF 1024

static __thread int in_hook = 0;
static __thread unsigned long shadow_seq = 0;

typedef struct {
    int active;
    int refs;                 /* descriptors in this process (diagnostics) */
    int *shared_refs;         /* memfd-backed MAP_SHARED count across fork/exec */
    int ref_fd;               /* inherited without CLOEXEC; explicitly handed off */
    char target[PATHBUF];
    char shadow[PATHBUF];
    char base[PATHBUF];       /* immutable pre-open snapshot for OCC */
    char ref_path[PATHBUF];
    char symbols[SYM_BUF];
    char owner[256];
} shadow_group;
static __thread shadow_group shadows[MAX_SHADOWS];
static __thread int fd_groups[MAX_FD_TRACK];
static __thread int fd_map_ready = 0;

/* Opt-in observability for the independent COW residual study. Timing rows are
 * buffered in memory and flushed only at process exit, so per-close profile I/O
 * does not contaminate the measured write path. The frozen persistent binary is
 * not replaced. */
#define PROFILE_MAX 128
typedef struct {
    char event[8];
    char target[PATHBUF];
    char shadow[PATHBUF];
    int preserve;
    int rc;
    int error;
    uint64_t total_ns, resolve_ns, lease_ns, prepare_ns, base_copy_ns;
    uint64_t shadow_copy_ns, register_ns, lock_ns, occ_ns, verdict_ns;
    uint64_t commit_ns, audit_ns, cleanup_ns;
} profile_row;
static __thread profile_row profile_rows[PROFILE_MAX];
static __thread unsigned int profile_count = 0;

static uint64_t profile_now(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static profile_row *profile_begin(const char *event, const char *target,
                                  const char *shadow) {
    const char *out = getenv("WG_PROFILE");
    if (!out || !*out || profile_count >= PROFILE_MAX) return NULL;
    profile_row *row = &profile_rows[profile_count++];
    memset(row, 0, sizeof *row);
    snprintf(row->event, sizeof row->event, "%s", event);
    snprintf(row->target, sizeof row->target, "%s", target ? target : "");
    snprintf(row->shadow, sizeof row->shadow, "%s", shadow ? shadow : "");
    return row;
}

static const char *env_or(const char *k, const char *d) {
    const char *v = getenv(k);
    return (v && *v) ? v : d;
}

static int is_write_flags(int flags) {
    return (flags & (O_WRONLY | O_RDWR | O_CREAT | O_TRUNC | O_APPEND)) != 0;
}

static int is_write_mode(const char *mode) {
    return mode && (strchr(mode, 'w') || strchr(mode, 'a') || strchr(mode, '+'));
}

static void resolve_path(const char *path, int dirfd, char *buf, size_t n) {
    if (!path) { buf[0] = '\0'; return; }
    if (path[0] == '/') { snprintf(buf, n, "%s", path); return; }
    char base[1024] = "";
    if (dirfd >= 0 && dirfd != AT_FDCWD) {
        char linkpath[64];
        snprintf(linkpath, sizeof linkpath, "/proc/self/fd/%d", dirfd);
        ssize_t r = readlink(linkpath, base, sizeof base - 1);
        if (r < 0) base[0] = '\0'; else base[r] = '\0';
    }
    if (!base[0] && !getcwd(base, sizeof base)) snprintf(base, sizeof base, ".");
    snprintf(buf, n, "%s/%s", base, path);
}

static void resolve_alias(char *buf, size_t n) {
    char tmp[PATHBUF];
    if (realpath(buf, tmp)) snprintf(buf, n, "%s", tmp);
}

static void resolved(const char *path, int dirfd, char *buf, size_t n) {
    resolve_path(path, dirfd, buf, n);
    resolve_alias(buf, n);
}

static int hard_denied(const char *path) {
    const char *d = getenv("WG_DENY");
    return path && d && *d && strstr(path, d) != NULL;
}

/* Return 0=no conflicting lease, 1=path lease, 2=symbol lease. */
static int lease_kind(const char *path, char *owner_out, size_t owner_n,
                      char *symbols_out, size_t symbols_n) {
    const char *lf = getenv("WG_LEASES");
    const char *me = getenv("WG_AGENT");
    if (!lf || !me || !*me || !path) return 0;
    FILE *f = fopen(lf, "r");
    if (!f) return 0;
    char line[4096];
    long now = (long)time(NULL);
    int result = 0;
    while (fgets(line, sizeof line, f)) {
        char *fields[5] = {0};
        char *p = line;
        int nf = 0;
        while (nf < 5 && p) {
            fields[nf++] = p;
            char *tab = strchr(p, '\t');
            if (tab) { *tab = 0; p = tab + 1; } else p = NULL;
        }
        if (nf < 3) continue;
        char *nl = strchr(fields[nf - 1], '\n'); if (nl) *nl = 0;
        if (strcmp(fields[0], path) == 0 && strcmp(fields[1], me) != 0 && atol(fields[2]) > now) {
            snprintf(owner_out, owner_n, "%s", fields[1]);
            const char *syms = (nf >= 5 && fields[4][0]) ? fields[4] : "*";
            snprintf(symbols_out, symbols_n, "%s", syms);
            result = strcmp(syms, "*") == 0 ? 1 : 2;
            break;
        }
    }
    fclose(f);
    return result;
}

static void emit(const char *path, const char *line) {
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { (void)!write(fd, line, strlen(line)); close(fd); }
}

static void profile_flush(void) {
    const char *out = getenv("WG_PROFILE");
    if (!out || !*out || profile_count == 0) return;
    char buf[PATHBUF * 2 + 2048];
    for (unsigned int i = 0; i < profile_count; i++) {
        const profile_row *r = &profile_rows[i];
        int n = snprintf(buf, sizeof buf,
            "{\"seq\":%u,\"pid\":%ld,\"event\":\"%s\",\"target\":\"%s\",\"shadow\":\"%s\","
            "\"preserve\":%d,\"rc\":%d,\"errno\":%d,"
            "\"total_ns\":%llu,\"resolve_ns\":%llu,\"lease_ns\":%llu,\"prepare_ns\":%llu,"
            "\"base_copy_ns\":%llu,\"shadow_copy_ns\":%llu,\"register_ns\":%llu,"
            "\"lock_ns\":%llu,\"occ_ns\":%llu,\"verdict_ns\":%llu,\"commit_ns\":%llu,"
            "\"audit_ns\":%llu,\"cleanup_ns\":%llu}\n",
            i, (long)getpid(), r->event, r->target, r->shadow, r->preserve, r->rc, r->error,
            (unsigned long long)r->total_ns, (unsigned long long)r->resolve_ns,
            (unsigned long long)r->lease_ns, (unsigned long long)r->prepare_ns,
            (unsigned long long)r->base_copy_ns, (unsigned long long)r->shadow_copy_ns,
            (unsigned long long)r->register_ns, (unsigned long long)r->lock_ns,
            (unsigned long long)r->occ_ns, (unsigned long long)r->verdict_ns,
            (unsigned long long)r->commit_ns, (unsigned long long)r->audit_ns,
            (unsigned long long)r->cleanup_ns);
        if (n > 0 && (size_t)n < sizeof buf) emit(out, buf);
    }
}

static void record_reject(const char *sc, const char *path, const char *owner,
                          const char *symbols) {
    static __thread unsigned long seq = 0;
    char file[512], buf[4096];
    long ts = (long)time(NULL);
    snprintf(file, sizeof file, "%s/cfs-reject-%ld-%ld-%lu.json",
             env_or("WG_REJECT_DIR", "/tmp"), (long)getpid(), ts, ++seq);
    int stale = strcmp(sc, "close-stale-base") == 0;
    snprintf(buf, sizeof buf,
             "{\"ts\":%ld,\"pid\":%ld,\"agent\":\"%s\",\"syscall\":\"%s\",\"path\":\"%s\","
             "\"errno\":\"%s\",\"lease_holder\":\"%s\",\"symbols\":\"%s\","
             "\"reason\":\"%s\","
             "\"suggestion\":\"%s\"}\n",
             ts, (long)getpid(), env_or("WG_AGENT", "?"), sc, path,
             stale ? "EAGAIN" : "EACCES", owner ? owner : "unknown", symbols ? symbols : "*",
             stale ? "target changed after the COW base snapshot; committing would lose an earlier update"
                   : "leased contract symbol changed or edit could not be validated",
             stale ? "retry from the latest target or use a non-overlapping file/symbol write"
                   : "modify a non-conflicting symbol/file, or retry after lease TTL");
    emit(file, buf);
}

static void audit(const char *sc, const char *path, const char *owner) {
    const char *log = getenv("WG_LOG");
    if (!log || !*log) return;
    char buf[1024];
    snprintf(buf, sizeof buf, "%ld %s %s%s%s\n", (long)time(NULL), sc, path,
             owner ? " owner=" : "", owner ? owner : "");
    emit(log, buf);
}

static int deny_now(const char *sc, const char *path, const char *owner, const char *symbols) {
    record_reject(sc, path, owner, symbols);
    audit("DENY", path, owner);
    errno = EACCES;
    return -1;
}

/* Optional framed Unix-socket protocol for a persistent AST verdict server.
 * Request: three network-order uint32 lengths followed by raw path/symbol bytes.
 * Response: uint8 status, uint32 JSON length, then one JSON object. Only a
 * complete frame with status 0 admits. Every transport/protocol error denies.
 * The default remains the original fresh-process differ; no silent fallback. */
static int socket_send_all(int fd, const void *data, size_t n) {
    const char *p = (const char *)data;
    while (n) {
        ssize_t w = send(fd, p, n, MSG_NOSIGNAL);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return -1;
        p += w; n -= (size_t)w;
    }
    return 0;
}

static int socket_recv_all(int fd, void *data, size_t n) {
    char *p = (char *)data;
    while (n) {
        ssize_t r = recv(fd, p, n, 0);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return -1;
        p += r; n -= (size_t)r;
    }
    return 0;
}

static int persistent_symbol_verdict(const char *target, const char *candidate,
                                     const char *symbols, const char *socket_path) {
    size_t lens[3] = {strlen(target), strlen(candidate), strlen(symbols)};
    if (!lens[0] || !lens[1] || lens[0] > PATH_MAX || lens[1] > PATH_MAX ||
        lens[2] > SYM_BUF || strlen(socket_path) >= sizeof(((struct sockaddr_un *)0)->sun_path))
        return -1;
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    long timeout_ms = 5000;
    const char *timeout_env = getenv("WG_SYMBOL_SOCKET_TIMEOUT_MS");
    if (timeout_env && *timeout_env) {
        char *end = NULL;
        long parsed = strtol(timeout_env, &end, 10);
        if (!end || *end || parsed < 1 || parsed > 60000) { close(fd); return -1; }
        timeout_ms = parsed;
    }
    struct timeval tv = {timeout_ms / 1000, (timeout_ms % 1000) * 1000};
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv) < 0 ||
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv) < 0) {
        close(fd); return -1;
    }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof addr.sun_path, "%s", socket_path);
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) < 0) { close(fd); return -1; }
    uint32_t header[3];
    for (int i = 0; i < 3; i++) header[i] = htonl((uint32_t)lens[i]);
    const char *parts[3] = {target, candidate, symbols};
    int ok = socket_send_all(fd, header, sizeof header) == 0;
    for (int i = 0; ok && i < 3; i++) ok = socket_send_all(fd, parts[i], lens[i]) == 0;
    unsigned char response[5] = {0};
    if (ok) ok = socket_recv_all(fd, response, sizeof response) == 0;
    uint32_t wire_json_len = 0;
    if (ok) memcpy(&wire_json_len, response + 1, sizeof wire_json_len);
    uint32_t json_len = ntohl(wire_json_len);
    char *json = NULL;
    if (ok && json_len >= 2 && json_len <= (1U << 20)) {
        json = malloc((size_t)json_len);
        ok = json && socket_recv_all(fd, json, json_len) == 0 &&
             json[0] == '{' && json[json_len - 1] == '}';
    } else ok = 0;
    int status = response[0];
    if (ok) {
        const char *expected = status == 0 ? "\"decision\":\"admit\"" :
                               (status == 13 || status == 2) ? "\"decision\":\"deny\"" : NULL;
        ok = expected && memmem(json, json_len, expected, strlen(expected)) != NULL;
    }
    free(json);
    close(fd);
    return ok && status == 0 ? 0 : -1;
}

/* Run the external AST differ when no persistent socket is explicitly set. */
static int symbol_verdict(const char *target, const char *candidate, const char *symbols) {
    const char *socket_path = getenv("WG_SYMBOL_SOCKET");
    if (socket_path && *socket_path)
        return persistent_symbol_verdict(target, candidate, symbols, socket_path);
    const char *diff = env_or("WG_SYMBOL_DIFF", SYMBOL_DIFF_PATH);
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        int nullfd = open("/dev/null", O_WRONLY);
        if (nullfd >= 0) { dup2(nullfd, STDOUT_FILENO); close(nullfd); }
        execlp("python3", "python3", diff, target, candidate, symbols, (char *)NULL);
        _exit(127);
    }
    int status = 0;
    if (waitpid(pid, &status, 0) < 0) return -1;
    return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : -1;
}

static void ensure_fd_map(void) {
    if (!fd_map_ready) {
        for (int i = 0; i < MAX_FD_TRACK; i++) fd_groups[i] = -1;
        fd_map_ready = 1;
    }
}

static int find_shadow(int fd) {
    ensure_fd_map();
    if (fd < 0 || fd >= MAX_FD_TRACK) return -1;
    int g = fd_groups[fd];
    return (g >= 0 && g < MAX_SHADOWS && shadows[g].active) ? g : -1;
}

static int map_group_refs(int g, int create, int inherited_fd) {
    /* Linux-only independent variant: no filesystem ref sidecar is created.
     * flags=0 deliberately keeps the memfd alive across exec; the exec state
     * carries its number and the constructor remaps that exact descriptor. */
    int fd = inherited_fd;
    if (create) {
        if (getenv("WG_REFMAP_FAIL_MEMFD")) { errno = ENOSYS; return -1; }
        fd = (int)syscall(SYS_memfd_create, "cfs-symbol-refmap", 0);
        if (fd < 0) return -1;
        if (ftruncate(fd, (off_t)sizeof(int)) < 0) {
            int saved = errno; close(fd); errno = saved; return -1;
        }
    } else {
        struct stat st;
        if (fd < 0) { errno = EBADF; return -1; }
        if (fstat(fd, &st) < 0) {
            int saved = errno; close(fd); errno = saved; return -1;
        }
        if (st.st_size != (off_t)sizeof(int)) {
            close(fd); errno = EINVAL; return -1;
        }
    }
    void *p = mmap(NULL, sizeof(int), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED) {
        int saved = errno; close(fd); errno = saved; return -1;
    }
    shadows[g].shared_refs = (int *)p;
    shadows[g].ref_fd = fd;
    if (create) *shadows[g].shared_refs = 1;
    return 0;
}

static int register_shadow(int fd, const char *target, const char *shadow,
                           const char *symbols, const char *owner) {
    ensure_fd_map();
    if (fd < 0 || fd >= MAX_FD_TRACK) return -1;
    for (int i = 0; i < MAX_SHADOWS; i++) {
        if (!shadows[i].active) {
            snprintf(shadows[i].target, PATHBUF, "%s", target);
            snprintf(shadows[i].shadow, PATHBUF, "%s", shadow);
            snprintf(shadows[i].base, PATHBUF, "%s.cfs-base", shadow);
            snprintf(shadows[i].ref_path, PATHBUF, "%s.cfs-refs", shadow);
            snprintf(shadows[i].symbols, SYM_BUF, "%s", symbols);
            snprintf(shadows[i].owner, sizeof shadows[i].owner, "%s", owner);
            shadows[i].shared_refs = NULL;
            shadows[i].ref_fd = -1;
            if (map_group_refs(i, 1, -1) < 0) return -1;
            shadows[i].active = 1;
            shadows[i].refs = 1;
            fd_groups[fd] = i;
            return 0;
        }
    }
    return -1;
}

static void group_inc(int g) {
    shadows[g].refs++;
    if (shadows[g].shared_refs) __sync_add_and_fetch(shadows[g].shared_refs, 1);
}

/* Returns the number of descriptor references remaining in *all* processes. */
static int group_dec(int g) {
    if (shadows[g].refs > 0) shadows[g].refs--;
    if (shadows[g].shared_refs) return __sync_sub_and_fetch(shadows[g].shared_refs, 1);
    return shadows[g].refs;
}

static void retire_shadow_local(int g) {
    int ref_fd = shadows[g].ref_fd;
    shadows[g].active = 0;
    shadows[g].refs = 0;
    if (shadows[g].shared_refs) munmap(shadows[g].shared_refs, sizeof(int));
    shadows[g].shared_refs = NULL;
    shadows[g].ref_fd = -1;
    if (ref_fd >= 0) close(ref_fd);
}

static int alias_shadow(int oldfd, int newfd) {
    int g = find_shadow(oldfd);
    if (g < 0 || newfd < 0 || newfd >= MAX_FD_TRACK) return -1;
    fd_groups[newfd] = g;
    group_inc(g);
    return 0;
}

/* A memfd-backed shared count is essential: a private per-process counter lets
 * a parent commit before its forked child has finished writing the same fd. */
static int drop_shadow_fd(int fd) {
    int g = find_shadow(fd);
    if (g < 0) return -1;
    fd_groups[fd] = -1;
    return group_dec(g) > 0 ? 1 : 0;
}

static void cleanup_shadow_paths(const char *shadow) {
    /* The suffix needs its own space; PATHBUF alone can truncate at -O3's
     * fortified snprintf checks when shadow approaches the path limit. */
    char sidecar[PATHBUF + 32];
    unlink(shadow);
    snprintf(sidecar, sizeof sidecar, "%s.cfs-base", shadow); unlink(sidecar);
    /* ref_fd is an anonymous memfd: close it in finish/retire, not unlink here. */
}

static int copy_contents(int dst_fd, const char *target) {
    int src = open(target, O_RDONLY);
    if (src < 0) return errno == ENOENT ? 0 : -1;
    char buf[16384];
    ssize_t n;
    if (lseek(dst_fd, 0, SEEK_SET) < 0) { close(src); return -1; }
    while ((n = read(src, buf, sizeof buf)) > 0) {
        ssize_t off = 0;
        while (off < n) {
            ssize_t w = write(dst_fd, buf + off, (size_t)(n - off));
            if (w < 0) { close(src); return -1; }
            off += w;
        }
    }
    close(src);
    return n < 0 ? -1 : 0;
}

/* Create a unique shadow and an immutable pre-open base snapshot. The latter
 * makes concurrent whole-file replacement an optimistic concurrency decision,
 * rather than silently losing an earlier compatible commit. */
static int prepare_shadow(const char *target, int preserve, char *shadow, size_t n,
                          profile_row *profile) {
    uint64_t started = profile_now();
    char base[PATHBUF];
    snprintf(shadow, n, "%s.cfs-shadow-%ld-%lu", target, (long)getpid(), ++shadow_seq);
    snprintf(base, sizeof base, "%s.cfs-base", shadow);
    int fd = open(shadow, O_RDWR | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return -1;
    int bfd = open(base, O_RDWR | O_CREAT | O_EXCL, 0600);
    uint64_t mark = profile_now();
    int copy_rc = bfd < 0 ? -1 : copy_contents(bfd, target);
    if (profile) profile->base_copy_ns = profile_now() - mark;
    if (bfd < 0 || copy_rc < 0) {
        if (bfd >= 0) close(bfd);
        close(fd); cleanup_shadow_paths(shadow); return -1;
    }
    close(bfd);
    mark = profile_now();
    copy_rc = preserve ? copy_contents(fd, target) : 0;
    if (profile) profile->shadow_copy_ns = profile_now() - mark;
    if (copy_rc < 0) {
        close(fd); cleanup_shadow_paths(shadow); return -1;
    }
    if (preserve) lseek(fd, 0, SEEK_SET);
    close(fd);
    if (profile) profile->prepare_ns = profile_now() - started;
    return 0;
}

static int files_equal(const char *a, const char *b) {
    int fa = open(a, O_RDONLY), fb = open(b, O_RDONLY);
    if (fa < 0 || fb < 0) { if (fa >= 0) close(fa); if (fb >= 0) close(fb); return 0; }
    char ba[16384], bb[16384];
    int equal = 1;
    for (;;) {
        ssize_t na = read(fa, ba, sizeof ba), nb = read(fb, bb, sizeof bb);
        if (na < 0 || nb < 0 || na != nb || (na > 0 && memcmp(ba, bb, (size_t)na) != 0)) {
            equal = 0; break;
        }
        if (na == 0) break;
    }
    close(fa); close(fb);
    return equal;
}

static int deny_stale_base(const shadow_group *entry) {
    record_reject("close-stale-base", entry->target, entry->owner, entry->symbols);
    audit("symbol-stale-base", entry->target, entry->owner);
    errno = EAGAIN;
    return -1;
}

static int finish_shadow(int idx) {
    uint64_t started = profile_now();
    shadow_group entry = shadows[idx];
    profile_row *profile = profile_begin("close", entry.target, entry.shadow);
    shadows[idx].active = 0;
    shadows[idx].refs = 0;
    shadows[idx].shared_refs = NULL;
    shadows[idx].ref_fd = -1;
    int rc = 0, lockfd = -1, saved = 0;
    char lockpath[PATHBUF + 32];
    snprintf(lockpath, sizeof lockpath, "%s.cfs-commit.lock", entry.target);
    uint64_t mark = profile_now();
    lockfd = open(lockpath, O_RDWR | O_CREAT, 0600);
    int lock_rc = lockfd < 0 ? -1 : flock(lockfd, LOCK_EX);
    if (profile) profile->lock_ns = profile_now() - mark;
    if (lockfd < 0 || lock_rc < 0) {
        rc = -1; saved = errno;
    } else {
        mark = profile_now();
        int same_base = files_equal(entry.target, entry.base);
        if (profile) profile->occ_ns = profile_now() - mark;
        if (!same_base) {
            /* A concurrent writer already replaced the target. Refuse this stale
             * whole-file candidate; a future version may add a three-way merge. */
            mark = profile_now();
            unlink(entry.shadow);
            if (profile) profile->commit_ns = profile_now() - mark;
            mark = profile_now();
            rc = deny_stale_base(&entry); saved = errno;
            if (profile) profile->audit_ns = profile_now() - mark;
        } else {
            mark = profile_now();
            int verdict = symbol_verdict(entry.target, entry.shadow, entry.symbols);
            if (profile) profile->verdict_ns = profile_now() - mark;
            if (verdict == 0) {
                mark = profile_now();
                if (rename(entry.shadow, entry.target) < 0) { rc = -1; saved = errno; }
                if (profile) profile->commit_ns = profile_now() - mark;
                if (rc == 0) {
                    mark = profile_now();
                    audit("symbol-commit", entry.target, NULL);
                    if (profile) profile->audit_ns = profile_now() - mark;
                }
            } else {
                mark = profile_now();
                unlink(entry.shadow);
                if (profile) profile->commit_ns = profile_now() - mark;
                mark = profile_now();
                rc = deny_now("close-symbol", entry.target, entry.owner, entry.symbols);
                saved = errno;
                if (profile) profile->audit_ns = profile_now() - mark;
            }
        }
    }
    mark = profile_now();
    if (lockfd >= 0) { flock(lockfd, LOCK_UN); close(lockfd); }
    if (entry.shared_refs) munmap(entry.shared_refs, sizeof(int));
    if (entry.ref_fd >= 0) close(entry.ref_fd);
    cleanup_shadow_paths(entry.shadow);
    if (profile) {
        profile->cleanup_ns = profile_now() - mark;
        profile->rc = rc;
        profile->error = rc < 0 ? (saved ? saved : EIO) : 0;
        profile->total_ns = profile_now() - started;
    }
    if (rc < 0) errno = saved ? saved : EIO;
    return rc;
}

static int open_impl(const char *sc, int (*real_open)(const char *, int, ...),
                     const char *path, int flags, mode_t mode) {
    if (in_hook) return real_open(path, flags, mode);
    if (!is_write_flags(flags)) { in_hook = 1; int fd = real_open(path, flags, mode); in_hook = 0; return fd; }
    uint64_t started = profile_now();
    in_hook = 1;
    char target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    uint64_t mark = profile_now();
    resolved(path, AT_FDCWD, target, sizeof target);
    uint64_t resolve_ns = profile_now() - mark;
    mark = profile_now();
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    uint64_t lease_ns = profile_now() - mark;
    if (hard_denied(target)) { int rc = deny_now(sc, target, "hard-deny", "*"); in_hook = 0; return rc; }
    if (kind == 1) { int rc = deny_now(sc, target, owner, symbols); in_hook = 0; return rc; }
    if (kind == 2) {
        profile_row *profile = profile_begin("open", target, "");
        if (profile) {
            profile->resolve_ns = resolve_ns;
            profile->lease_ns = lease_ns;
            profile->preserve = !(flags & O_TRUNC);
        }
        char shadow[PATHBUF];
        int preserve = !(flags & O_TRUNC);
        if (getenv("WG_DEBUG")) dprintf(STDERR_FILENO, "[symbol-gate] prepare target=%s\n", target);
        if (prepare_shadow(target, preserve, shadow, sizeof shadow, profile) < 0) {
            if (profile) { profile->rc = -1; profile->error = errno; profile->total_ns = profile_now() - started; }
            in_hook = 0; return -1;
        }
        if (profile) snprintf(profile->shadow, sizeof profile->shadow, "%s", shadow);
        if (getenv("WG_DEBUG")) dprintf(STDERR_FILENO, "[symbol-gate] prepared shadow=%s\n", shadow);
        mark = profile_now();
        int fd = real_open(shadow, flags & ~O_EXCL, mode);
        int register_rc = fd < 0 ? -1 : register_shadow(fd, target, shadow, symbols, owner);
        if (profile) profile->register_ns = profile_now() - mark;
        if (getenv("WG_DEBUG")) dprintf(STDERR_FILENO, "[symbol-gate] real shadow fd=%d\n", fd);
        if (fd < 0 || register_rc < 0) {
            if (profile) { profile->rc = -1; profile->error = errno; profile->total_ns = profile_now() - started; }
            if (fd >= 0) close(fd);
            cleanup_shadow_paths(shadow);
            in_hook = 0; errno = EMFILE; return -1;
        }
        if (flags & O_APPEND) lseek(fd, 0, SEEK_END);
        if (getenv("WG_DEBUG")) dprintf(STDERR_FILENO, "[symbol-gate] open target=%s shadow=%s fd=%d\n", target, shadow, fd);
        if (profile) { profile->rc = 0; profile->total_ns = profile_now() - started; }
        in_hook = 0;
        return fd;
    }
    int fd = real_open(target, flags, mode);
    if (fd >= 0) audit(sc, target, NULL);
    in_hook = 0;
    return fd;
}

static int openat_impl(const char *sc, int (*real_at)(int, const char *, int, ...),
                       int dirfd, const char *path, int flags, mode_t mode) {
    if (in_hook) return real_at(dirfd, path, flags, mode);
    if (!is_write_flags(flags)) { in_hook = 1; int fd = real_at(dirfd, path, flags, mode); in_hook = 0; return fd; }
    uint64_t started = profile_now();
    in_hook = 1;
    char target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    uint64_t mark = profile_now();
    resolved(path, dirfd, target, sizeof target);
    uint64_t resolve_ns = profile_now() - mark;
    mark = profile_now();
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    uint64_t lease_ns = profile_now() - mark;
    if (hard_denied(target)) { int rc = deny_now(sc, target, "hard-deny", "*"); in_hook = 0; return rc; }
    if (kind == 1) { int rc = deny_now(sc, target, owner, symbols); in_hook = 0; return rc; }
    if (kind == 2) {
        profile_row *profile = profile_begin("open", target, "");
        if (profile) {
            profile->resolve_ns = resolve_ns;
            profile->lease_ns = lease_ns;
            profile->preserve = !(flags & O_TRUNC);
        }
        char shadow[PATHBUF];
        int preserve = !(flags & O_TRUNC);
        if (prepare_shadow(target, preserve, shadow, sizeof shadow, profile) < 0) {
            if (profile) { profile->rc = -1; profile->error = errno; profile->total_ns = profile_now() - started; }
            in_hook = 0; return -1;
        }
        if (profile) snprintf(profile->shadow, sizeof profile->shadow, "%s", shadow);
        mark = profile_now();
        int fd = real_at(AT_FDCWD, shadow, flags & ~O_EXCL, mode);
        int register_rc = fd < 0 ? -1 : register_shadow(fd, target, shadow, symbols, owner);
        if (profile) profile->register_ns = profile_now() - mark;
        if (fd < 0 || register_rc < 0) {
            if (profile) { profile->rc = -1; profile->error = errno; profile->total_ns = profile_now() - started; }
            if (fd >= 0) close(fd);
            cleanup_shadow_paths(shadow);
            in_hook = 0;
            errno = EMFILE;
            return -1;
        }
        if (flags & O_APPEND) lseek(fd, 0, SEEK_END);
        if (profile) { profile->rc = 0; profile->total_ns = profile_now() - started; }
        in_hook = 0; return fd;
    }
    int fd = real_at(AT_FDCWD, target, flags, mode);
    if (fd >= 0) audit(sc, target, NULL);
    in_hook = 0; return fd;
}

#define RESOLVE(sym) static typeof(sym) *real; if (!real) real = (typeof(sym) *)dlsym(RTLD_NEXT, #sym)

/* fork() duplicates every descriptor without calling dup(). Add one shared
 * reference per active group for the child's entire inherited fd table. */
pid_t fork(void) {
    RESOLVE(fork);
    if (in_hook) return real();
    in_hook = 1;
    for (int g = 0; g < MAX_SHADOWS; g++)
        if (shadows[g].active && shadows[g].shared_refs)
            __sync_add_and_fetch(shadows[g].shared_refs, 1);
    pid_t pid = real();
    if (pid < 0) {
        for (int g = 0; g < MAX_SHADOWS; g++)
            if (shadows[g].active && shadows[g].shared_refs)
                __sync_sub_and_fetch(shadows[g].shared_refs, 1);
    }
    in_hook = 0;
    return pid;
}

int open(const char *path, int flags, ...) {
    RESOLVE(open);
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return open_impl("open", real, path, flags, mode);
}

int open64(const char *path, int flags, ...) {
    RESOLVE(open64);
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return open_impl("open64", real, path, flags, mode);
}

int openat(int dirfd, const char *path, int flags, ...) {
    RESOLVE(openat);
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return openat_impl("openat", real, dirfd, path, flags, mode);
}

int openat64(int dirfd, const char *path, int flags, ...) {
    RESOLVE(openat64);
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return openat_impl("openat64", real, dirfd, path, flags, mode);
}

int creat(const char *path, mode_t mode) {
    RESOLVE(creat);
    if (in_hook) return real(path, mode);
    static int (*real_open)(const char *, int, ...) = NULL;
    if (!real_open) real_open = dlsym(RTLD_NEXT, "open");
    return open_impl("creat", real_open, path, O_WRONLY | O_CREAT | O_TRUNC, mode);
}

ssize_t write(int fd, const void *buf, size_t count) {
    RESOLVE(write);
    if (in_hook) return real(fd, buf, count);
    if (getenv("WG_DEBUG")) {
        in_hook = 1;
        dprintf(STDERR_FILENO, "[symbol-gate] write fd=%d count=%zu shadow_idx=%d\n", fd, count, find_shadow(fd));
        in_hook = 0;
    }
    return real(fd, buf, count);
}

ssize_t pwrite(int fd, const void *buf, size_t count, off_t offset) {
    RESOLVE(pwrite);
    if (in_hook) return real(fd, buf, count, offset);
    if (getenv("WG_DEBUG")) {
        in_hook = 1;
        dprintf(STDERR_FILENO, "[symbol-gate] pwrite fd=%d count=%zu offset=%ld shadow_idx=%d\n", fd, count, (long)offset, find_shadow(fd));
        in_hook = 0;
    }
    return real(fd, buf, count, offset);
}

int close(int fd) {
    RESOLVE(close);
    if (in_hook) return real(fd);
    in_hook = 1;
    int idx = find_shadow(fd);
    if (getenv("WG_DEBUG")) dprintf(STDERR_FILENO, "[symbol-gate] close fd=%d shadow_idx=%d refs=%d\n", fd, idx, idx >= 0 ? shadows[idx].refs : 0);
    int rc = real(fd);
    if (rc == 0 && idx >= 0) {
        int remaining = drop_shadow_fd(fd);
        if (remaining == 0) rc = finish_shadow(idx);
        else if (remaining > 0 && shadows[idx].refs == 0) retire_shadow_local(idx);
    }
    in_hook = 0;
    return rc;
}

static FILE *fopen_impl(const char *sc, FILE *(*real_fopen)(const char *, const char *),
                        const char *path, const char *mode) {
    if (in_hook) return real_fopen(path, mode);
    if (!is_write_mode(mode)) { in_hook = 1; FILE *f = real_fopen(path, mode); in_hook = 0; return f; }
    uint64_t started = profile_now();
    in_hook = 1;
    char target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    uint64_t mark = profile_now();
    resolved(path, AT_FDCWD, target, sizeof target);
    uint64_t resolve_ns = profile_now() - mark;
    mark = profile_now();
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    uint64_t lease_ns = profile_now() - mark;
    if (hard_denied(target) || kind == 1) {
        deny_now(sc, target, kind == 1 ? owner : "hard-deny", symbols);
        in_hook = 0; return NULL;
    }
    if (kind == 2) {
        profile_row *profile = profile_begin("open", target, "");
        if (profile) {
            profile->resolve_ns = resolve_ns;
            profile->lease_ns = lease_ns;
            profile->preserve = mode[0] != 'w';
        }
        char shadow[PATHBUF];
        int preserve = mode[0] != 'w';
        if (prepare_shadow(target, preserve, shadow, sizeof shadow, profile) < 0) {
            if (profile) { profile->rc = -1; profile->error = errno; profile->total_ns = profile_now() - started; }
            in_hook = 0; return NULL;
        }
        if (profile) snprintf(profile->shadow, sizeof profile->shadow, "%s", shadow);
        mark = profile_now();
        FILE *f = real_fopen(shadow, mode);
        int register_rc = !f ? -1 : register_shadow(fileno(f), target, shadow, symbols, owner);
        if (profile) profile->register_ns = profile_now() - mark;
        if (!f || register_rc < 0) {
            if (profile) { profile->rc = -1; profile->error = errno; profile->total_ns = profile_now() - started; }
            if (f) fclose(f);
            cleanup_shadow_paths(shadow);
            in_hook = 0;
            errno = EMFILE;
            return NULL;
        }
        if (profile) { profile->rc = 0; profile->total_ns = profile_now() - started; }
        in_hook = 0; return f;
    }
    FILE *f = real_fopen(target, mode);
    if (f) audit(sc, target, NULL);
    in_hook = 0; return f;
}

FILE *fopen(const char *path, const char *mode) {
    RESOLVE(fopen);
    return fopen_impl("fopen", real, path, mode);
}

FILE *fopen64(const char *path, const char *mode) {
    RESOLVE(fopen64);
    return fopen_impl("fopen64", real, path, mode);
}

int fclose(FILE *stream) {
    RESOLVE(fclose);
    if (in_hook) return real(stream);
    in_hook = 1;
    int fd = fileno(stream);
    int idx = find_shadow(fd);
    int rc = real(stream);
    if (rc == 0 && idx >= 0) {
        int remaining = drop_shadow_fd(fd);
        if (remaining == 0) rc = finish_shadow(idx);
        else if (remaining > 0 && shadows[idx].refs == 0) retire_shadow_local(idx);
    }
    in_hook = 0;
    return rc;
}

static int gate_destructive(const char *sc, const char *path, int dirfd) {
    char target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    resolved(path, dirfd, target, sizeof target);
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    if (hard_denied(target)) return deny_now(sc, target, "hard-deny", "*");
    if (kind) return deny_now(sc, target, owner, symbols);
    audit(sc, target, NULL);
    return 0;
}

int rename(const char *oldpath, const char *newpath) {
    RESOLVE(rename);
    if (in_hook) return real(oldpath, newpath);
    in_hook = 1;
    char oldp[PATHBUF], target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    resolved(oldpath, AT_FDCWD, oldp, sizeof oldp);
    resolved(newpath, AT_FDCWD, target, sizeof target);
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    int rc = 0;
    if (hard_denied(target) || kind == 1) rc = deny_now("rename-dst", target, kind == 1 ? owner : "hard-deny", symbols);
    else if (kind == 2 && symbol_verdict(target, oldp, symbols) != 0)
        rc = deny_now("rename-symbol", target, owner, symbols);
    else rc = real(oldpath, newpath);
    in_hook = 0;
    return rc;
}

int renameat(int oldfd, const char *oldpath, int newfd, const char *newpath) {
    RESOLVE(renameat);
    if (in_hook) return real(oldfd, oldpath, newfd, newpath);
    in_hook = 1;
    char oldp[PATHBUF], target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    resolved(oldpath, oldfd, oldp, sizeof oldp);
    resolved(newpath, newfd, target, sizeof target);
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    int rc = 0;
    if (hard_denied(target) || kind == 1) rc = deny_now("renameat-dst", target, kind == 1 ? owner : "hard-deny", symbols);
    else if (kind == 2 && symbol_verdict(target, oldp, symbols) != 0)
        rc = deny_now("renameat-symbol", target, owner, symbols);
    else rc = real(oldfd, oldpath, newfd, newpath);
    in_hook = 0;
    return rc;
}

int truncate(const char *path, off_t length) {
    RESOLVE(truncate);
    if (in_hook) return real(path, length);
    in_hook = 1;
    int rc = gate_destructive("truncate", path, AT_FDCWD) < 0 ? -1 : real(path, length);
    in_hook = 0; return rc;
}

int unlink(const char *path) {
    RESOLVE(unlink);
    if (in_hook) return real(path);
    in_hook = 1;
    int rc = gate_destructive("unlink", path, AT_FDCWD) < 0 ? -1 : real(path);
    in_hook = 0; return rc;
}

int unlinkat(int dirfd, const char *path, int flags) {
    RESOLVE(unlinkat);
    if (in_hook) return real(dirfd, path, flags);
    in_hook = 1;
    int rc = gate_destructive("unlinkat", path, dirfd) < 0 ? -1 : real(dirfd, path, flags);
    in_hook = 0; return rc;
}

int remove(const char *path) {
    RESOLVE(remove);
    if (in_hook) return real(path);
    in_hook = 1;
    int rc = gate_destructive("remove", path, AT_FDCWD) < 0 ? -1 : real(path);
    in_hook = 0; return rc;
}

FILE *freopen(const char *path, const char *mode, FILE *stream) {
    RESOLVE(freopen);
    if (in_hook) return real(path, mode, stream);
    /* The stream's original descriptor cannot be safely shadowed by this minimal
     * prototype. Fail closed on any conflicting lease instead of risking target
     * mutation; unleased freopen retains normal libc behaviour. */
    in_hook = 1;
    char target[PATHBUF], owner[256] = "", symbols[SYM_BUF] = "*";
    resolved(path, AT_FDCWD, target, sizeof target);
    int kind = lease_kind(target, owner, sizeof owner, symbols, sizeof symbols);
    FILE *f;
    if (is_write_mode(mode) && (hard_denied(target) || kind)) {
        deny_now("freopen", target, kind ? owner : "hard-deny", symbols);
        f = NULL;
    } else f = real(path, mode, stream);
    in_hook = 0;
    return f;
}

int dup(int oldfd) {
    RESOLVE(dup);
    if (in_hook) return real(oldfd);
    in_hook = 1;
    int fd = real(oldfd);
    if (fd >= 0) alias_shadow(oldfd, fd);
    in_hook = 0;
    return fd;
}

int dup2(int oldfd, int newfd) {
    RESOLVE(dup2);
    if (in_hook || oldfd == newfd) return real(oldfd, newfd);
    in_hook = 1;
    int old_group = find_shadow(oldfd);
    int new_group = find_shadow(newfd);
    int rc = real(oldfd, newfd);
    if (rc >= 0 && old_group != new_group) {
        fd_groups[newfd] = old_group;
        if (old_group >= 0) group_inc(old_group);
        if (new_group >= 0) {
            int remaining = group_dec(new_group);
            if (remaining == 0) finish_shadow(new_group);
            else if (remaining > 0 && shadows[new_group].refs == 0) retire_shadow_local(new_group);
        }
    }
    in_hook = 0;
    return rc;
}

int dup3(int oldfd, int newfd, int flags) {
    RESOLVE(dup3);
    if (in_hook || oldfd == newfd) return real(oldfd, newfd, flags);
    in_hook = 1;
    int old_group = find_shadow(oldfd);
    int new_group = find_shadow(newfd);
    int rc = real(oldfd, newfd, flags);
    if (rc >= 0 && old_group != new_group) {
        fd_groups[newfd] = old_group;
        if (old_group >= 0) group_inc(old_group);
        if (new_group >= 0) {
            int remaining = group_dec(new_group);
            if (remaining == 0) finish_shadow(new_group);
            else if (remaining > 0 && shadows[new_group].refs == 0) retire_shadow_local(new_group);
        }
    }
    in_hook = 0;
    return rc;
}

int fcntl(int fd, int cmd, ...) {
    RESOLVE(fcntl);
    va_list ap;
    va_start(ap, cmd);
    int rc;
    switch (cmd) {
        case F_GETFD: case F_GETFL: case F_GETOWN: case F_GETSIG:
#ifdef F_GETLEASE
        case F_GETLEASE:
#endif
#ifdef F_GETPIPE_SZ
        case F_GETPIPE_SZ:
#endif
#ifdef F_GET_SEALS
        case F_GET_SEALS:
#endif
            rc = real(fd, cmd);
            break;
        case F_SETFD: case F_SETFL: case F_SETOWN: case F_SETSIG:
        case F_DUPFD: case F_DUPFD_CLOEXEC:
#ifdef F_SETLEASE
        case F_SETLEASE:
#endif
#ifdef F_NOTIFY
        case F_NOTIFY:
#endif
        {
            int arg = va_arg(ap, int);
            rc = real(fd, cmd, arg);
            break;
        }
        default: {
            void *arg = va_arg(ap, void *);
            rc = real(fd, cmd, arg);
            break;
        }
    }
    va_end(ap);
    if (!in_hook && rc >= 0 && (cmd == F_DUPFD || cmd == F_DUPFD_CLOEXEC)) {
        in_hook = 1;
        alias_shadow(fd, rc);
        in_hook = 0;
    }
    return rc;
}

/* ---- exec/exit lifetime handling ---------------------------------------
 * Shell redirection commonly opens a file, dup2s it onto stdout and execs the
 * writer. The fd survives exec, but a naive in-memory shadow map does not.
 * We hand the map through a per-uid/per-pid state file and rebuild it in the
 * constructor of the next image. Normal and _exit paths validate all remaining
 * groups before the kernel closes their descriptors. SIGKILL still requires an
 * external reaper and is documented as a boundary, not silently claimed safe.
 */
static void exec_state_dir(char *buf, size_t n) {
    snprintf(buf, n, "/tmp/cfs-symbol-exec-%ld", (long)getuid());
}

static int exec_state_save(char *out, size_t outn) {
    out[0] = '\0';
    char dir[256], path[PATH_MAX];
    exec_state_dir(dir, sizeof dir);
    (void)syscall(SYS_mkdir, dir, 0700);
    static __thread unsigned long seq = 0;
    snprintf(path, sizeof path, "%s/%ld-%ld-%lu.tsv", dir, (long)getpid(), (long)time(NULL), ++seq);
    int fd = syscall(SYS_openat, AT_FDCWD, path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return -1;
    int survivors[MAX_SHADOWS] = {0};
    int lines = 0;
    for (int i = 0; i < MAX_FD_TRACK; i++) {
        int g = find_shadow(i);
        if (g < 0) continue;
        int fl = fcntl(i, F_GETFD);
        if (fl >= 0 && (fl & FD_CLOEXEC)) continue;
        char line[PATHBUF * 2 + SYM_BUF + 320];
        int n = snprintf(line, sizeof line, "%d\t%s\t%s\t%s\t%s\t%d\n", i,
                         shadows[g].shadow, shadows[g].target, shadows[g].owner,
                         shadows[g].symbols, shadows[g].ref_fd);
        if (n > 0 && syscall(SYS_write, fd, line, (size_t)n) == n) {
            survivors[g]++;
            lines++;
        }
    }
    syscall(SYS_close, fd);
    if (!lines) {
        syscall(SYS_unlinkat, AT_FDCWD, path, 0);
        return 0;
    }
    /* If every alias was close-on-exec, no new image can finish the group. */
    for (int g = 0; g < MAX_SHADOWS; g++)
        if (shadows[g].active && survivors[g] == 0) finish_shadow(g);
    snprintf(out, outn, "%s", path);
    return 1;
}

static void exec_state_discard(const char *path) {
    if (path && *path) syscall(SYS_unlinkat, AT_FDCWD, path, 0);
}

static void exec_state_load_one(const char *path) {
    int fd = syscall(SYS_openat, AT_FDCWD, path, O_RDONLY);
    if (fd < 0) return;
    size_t cap = 1 << 20, used = 0;
    char *buf = malloc(cap + 1);
    if (!buf) { syscall(SYS_close, fd); return; }
    for (;;) {
        ssize_t n = syscall(SYS_read, fd, buf + used, cap - used);
        if (n <= 0) break;
        used += (size_t)n;
        if (used == cap) break;
    }
    syscall(SYS_close, fd);
    buf[used] = '\0';
    ensure_fd_map();
    char *save_line = NULL;
    for (char *line = strtok_r(buf, "\n", &save_line); line; line = strtok_r(NULL, "\n", &save_line)) {
        char *p = line, *fields[6] = {0};
        for (int i = 0; i < 6 && p; i++) {
            fields[i] = p;
            char *tab = strchr(p, '\t');
            if (tab) { *tab = '\0'; p = tab + 1; } else p = NULL;
        }
        if (!fields[0] || !fields[1] || !fields[2] || !fields[3] || !fields[4] || !fields[5]) continue;
        int target_fd = atoi(fields[0]);
        int inherited_ref_fd = atoi(fields[5]);
        if (target_fd < 0 || target_fd >= MAX_FD_TRACK || inherited_ref_fd < 0) continue;
        int g = -1;
        for (int i = 0; i < MAX_SHADOWS; i++)
            if (shadows[i].active && strcmp(shadows[i].shadow, fields[1]) == 0) { g = i; break; }
        if (g >= 0 && shadows[g].ref_fd != inherited_ref_fd) continue;
        if (g < 0) {
            for (int i = 0; i < MAX_SHADOWS; i++) if (!shadows[i].active) {
                g = i;
                shadows[g].active = 0;
                shadows[g].refs = 0;
                shadows[g].shared_refs = NULL;
                shadows[g].ref_fd = -1;
                snprintf(shadows[g].shadow, PATHBUF, "%s", fields[1]);
                snprintf(shadows[g].base, PATHBUF, "%s.cfs-base", fields[1]);
                snprintf(shadows[g].ref_path, PATHBUF, "%s.cfs-refs", fields[1]);
                snprintf(shadows[g].target, PATHBUF, "%s", fields[2]);
                snprintf(shadows[g].owner, sizeof shadows[g].owner, "%s", fields[3]);
                snprintf(shadows[g].symbols, SYM_BUF, "%s", fields[4]);
                if (map_group_refs(g, 0, inherited_ref_fd) < 0) { g = -1; break; }
                shadows[g].active = 1;
                break;
            }
        }
        if (g >= 0) {
            fd_groups[target_fd] = g;
            shadows[g].refs++;
        }
    }
    free(buf);
}

__attribute__((constructor)) static void symbol_gate_init(void) {
    in_hook = 1;
    char dir[256], prefix[64];
    exec_state_dir(dir, sizeof dir);
    snprintf(prefix, sizeof prefix, "%ld-", (long)getpid());
    DIR *dp = opendir(dir);
    if (dp) {
        struct dirent *de;
        while ((de = readdir(dp)) != NULL) {
            if (strncmp(de->d_name, prefix, strlen(prefix)) != 0) continue;
            char path[PATH_MAX];
            snprintf(path, sizeof path, "%s/%s", dir, de->d_name);
            exec_state_load_one(path);
            syscall(SYS_unlinkat, AT_FDCWD, path, 0);
        }
        closedir(dp);
    }
    in_hook = 0;
}

static void finalize_all_groups(void) {
    ensure_fd_map();
    for (int g = 0; g < MAX_SHADOWS; g++) {
        if (!shadows[g].active) continue;
        for (int fd = 0; fd < MAX_FD_TRACK; fd++) {
            if (fd_groups[fd] != g) continue;
            (void)syscall(SYS_close, fd);
            fd_groups[fd] = -1;
            (void)group_dec(g);
        }
        if (shadows[g].active && shadows[g].shared_refs && *shadows[g].shared_refs <= 0)
            finish_shadow(g);
        else if (shadows[g].active)
            retire_shadow_local(g);
    }
}

__attribute__((destructor)) static void symbol_gate_destroy(void) {
    if (in_hook) return;
    in_hook = 1;
    finalize_all_groups();
    profile_flush();
    in_hook = 0;
}

void _exit(int status) {
    RESOLVE(_exit);
    if (!in_hook) { in_hook = 1; finalize_all_groups(); profile_flush(); in_hook = 0; }
    real(status);
    __builtin_unreachable();
}

void _Exit(int status) {
    RESOLVE(_Exit);
    if (!in_hook) { in_hook = 1; finalize_all_groups(); profile_flush(); in_hook = 0; }
    real(status);
    __builtin_unreachable();
}

int execve(const char *path, char *const argv[], char *const envp[]) {
    RESOLVE(execve);
    if (in_hook) return real(path, argv, envp);
    in_hook = 1;
    char state[PATH_MAX];
    exec_state_save(state, sizeof state);
    int rc = real(path, argv, envp);
    exec_state_discard(state);
    in_hook = 0;
    return rc;
}

int execv(const char *path, char *const argv[]) {
    RESOLVE(execv);
    if (in_hook) return real(path, argv);
    in_hook = 1;
    char state[PATH_MAX];
    exec_state_save(state, sizeof state);
    int rc = real(path, argv);
    exec_state_discard(state);
    in_hook = 0;
    return rc;
}

int execvp(const char *file, char *const argv[]) {
    RESOLVE(execvp);
    if (in_hook) return real(file, argv);
    in_hook = 1;
    char state[PATH_MAX];
    exec_state_save(state, sizeof state);
    int rc = real(file, argv);
    exec_state_discard(state);
    in_hook = 0;
    return rc;
}

int execvpe(const char *file, char *const argv[], char *const envp[]) {
    RESOLVE(execvpe);
    if (in_hook) return real(file, argv, envp);
    in_hook = 1;
    char state[PATH_MAX];
    exec_state_save(state, sizeof state);
    int rc = real(file, argv, envp);
    exec_state_discard(state);
    in_hook = 0;
    return rc;
}

int fexecve(int fd, char *const argv[], char *const envp[]) {
    RESOLVE(fexecve);
    if (in_hook) return real(fd, argv, envp);
    in_hook = 1;
    char state[PATH_MAX];
    exec_state_save(state, sizeof state);
    int rc = real(fd, argv, envp);
    exec_state_discard(state);
    in_hook = 0;
    return rc;
}
