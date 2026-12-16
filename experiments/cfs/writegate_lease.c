/*
 * writegate_lease.c — 带租约表的 LD_PRELOAD 写时门禁
 *
 * 与 writegate.c 的区别：拒绝规则不再是简单的路径子串，而是查询租约表
 * （WG_LEASES 指向的 TSV）。若目标路径被**另一个 Agent** 持有的未过期租约覆盖，
 * 则写入返回 EACCES，并落结构化拒绝记录。
 *
 * 环境变量：
 *   WG_AGENT     当前 Agent 标识（必填，否则不做租约判定）
 *   WG_LEASES    租约表路径（TSV: path\towner\texpires\ttoken）
 *   WG_REJECT_DIR 拒绝记录目录
 *   WG_LOG       审计日志（可选）
 *   WG_DENY      额外的硬拒绝子串（可选，用于回归测试）
 *
 * 边界：只拦 libc 入口；静态链接/直接 syscall 会绕过。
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
#include <time.h>
#include <unistd.h>
#include <stdint.h>
#include <inttypes.h>

static __thread int in_hook = 0;

static const char *env_or(const char *k, const char *d) {
    const char *v = getenv(k);
    return (v && *v) ? v : d;
}

static int is_write_flags(int flags) {
    return (flags & (O_WRONLY | O_RDWR | O_CREAT | O_TRUNC | O_APPEND)) != 0;
}

static uint64_t lease_hash(const char *s) {
    /* FNV-1a 64: bucket names need not be cryptographic; every record retains
     * the full path and is checked exactly, so collisions only cost time. */
    uint64_t h = UINT64_C(14695981039346656037);
    while (*s) { h ^= (unsigned char)*s++; h *= UINT64_C(1099511628211); }
    return h;
}

static const char *lease_conflict_file(const char *path, const char *file) {
    static char owner[256];
    const char *me = getenv("WG_AGENT");
    FILE *f = fopen(file, "r");
    if (!f) return NULL;
    char line[4096];
    long now = (long)time(NULL);
    const char *hit = NULL;
    while (fgets(line, sizeof line, f)) {
        char *p = line;
        char *t1 = strchr(p, '\t'); if (!t1) continue; *t1 = 0;
        char *ow = t1 + 1;
        char *t2 = strchr(ow, '\t'); if (!t2) continue; *t2 = 0;
        char *ex = t2 + 1;
        char *t3 = strchr(ex, '\t'); if (t3) *t3 = 0;
        if (strcmp(p, path) == 0 && strcmp(ow, me) != 0 && atol(ex) > now) {
            snprintf(owner, sizeof owner, "%s", ow);
            hit = owner;
            break;
        }
    }
    fclose(f);
    return hit;
}

/* 返回冲突租约的 owner（静态缓冲区，仅用于日志），无冲突返回 NULL。
 * WG_LEASE_INDEX selects hashed per-bucket files; otherwise retain the
 * original linear TSV lookup for backwards-compatible comparisons. */
static const char *lease_conflict(const char *path) {
    const char *lf = getenv("WG_LEASES");
    const char *me = getenv("WG_AGENT");
    if (!me || !*me || !path) return NULL;
    const char *index = getenv("WG_LEASE_INDEX");
    if (index && *index) {
        char bucket[PATH_MAX];
        snprintf(bucket, sizeof bucket, "%s/%016" PRIx64 ".tsv", index, lease_hash(path));
        return lease_conflict_file(path, bucket);
    }
    if (!lf) return NULL;
    return lease_conflict_file(path, lf);
}

static int hard_denied(const char *path) {
    const char *d = getenv("WG_DENY");
    return path && d && *d && strstr(path, d) != NULL;
}

static void emit(const char *path, const char *line) {
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) { (void)!write(fd, line, strlen(line)); close(fd); }
}

static void record_reject(const char *sc, const char *path, const char *owner) {
    static __thread unsigned long seq = 0;
    char file[512], buf[2048];
    long ts = (long)time(NULL);
    snprintf(file, sizeof file, "%s/cfs-reject-%ld-%ld-%lu.json",
             env_or("WG_REJECT_DIR", "/tmp"), (long)getpid(), ts, ++seq);
    snprintf(buf, sizeof buf,
             "{\"ts\":%ld,\"pid\":%ld,\"agent\":\"%s\",\"syscall\":\"%s\",\"path\":\"%s\","
             "\"errno\":\"EACCES\",\"lease_holder\":\"%s\","
             "\"reason\":\"path leased by another agent\","
             "\"suggestion\":\"modify a non-conflicting file, or retry after lease TTL\"}\n",
             ts, (long)getpid(), env_or("WG_AGENT", "?"), sc, path, owner ? owner : "unknown");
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


/* Resolve to an absolute path so that relative paths and dirfd-relative opens
 * cannot escape the lease table lookup. */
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
    if (base[0] == '\0') {
        if (!getcwd(base, sizeof base)) snprintf(base, sizeof base, ".");
    }
    snprintf(buf, n, "%s/%s", base, path);
}

/* Collapse symlink aliases so that writing through a link cannot escape a lease
 * on the real file. Hard links remain a documented limitation: they share an
 * inode but have no canonical path to resolve to. */
static void resolve_alias(char *buf, size_t n) {
    char tmp[2048];
    if (realpath(buf, tmp)) {
        snprintf(buf, n, "%s", tmp);
    }
}

static int is_write_mode(const char *mode) {
    if (!mode) return 0;
    return strchr(mode, 'w') != NULL || strchr(mode, 'a') != NULL || strchr(mode, '+') != NULL;
}

static int gate_at(const char *sc, const char *path, int dirfd) {
    char resolved[2048];
    resolve_path(path, dirfd, resolved, sizeof resolved);
    resolve_alias(resolved, sizeof resolved);
    path = resolved;
    if (!path) return 0;
    if (hard_denied(path)) { record_reject(sc, path, "hard-deny"); audit("DENY", path, "hard-deny"); errno = EACCES; return -1; }
    const char *owner = lease_conflict(path);
    if (owner) { record_reject(sc, path, owner); audit("DENY", path, owner); errno = EACCES; return -1; }
    audit(sc, path, NULL);
    return 0;
}

static int gate(const char *sc, const char *path) {
    return gate_at(sc, path, AT_FDCWD);
}

#define RESOLVE(sym) static typeof(sym) *real; if (!real) real = (typeof(sym) *)dlsym(RTLD_NEXT, #sym)

int open(const char *path, int flags, ...) {
    RESOLVE(open);
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    if (in_hook) return real(path, flags, mode);
    in_hook = 1;
    int rc = (is_write_flags(flags) && gate("open", path) < 0) ? -1 : real(path, flags, mode);
    in_hook = 0;
    return rc;
}

int open64(const char *path, int flags, ...) {
    RESOLVE(open64);
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    if (in_hook) return real(path, flags, mode);
    in_hook = 1;
    int rc = (is_write_flags(flags) && gate("open64", path) < 0) ? -1 : real(path, flags, mode);
    in_hook = 0;
    return rc;
}

static int openat_common(const char *sc, int dirfd, const char *path, int flags, mode_t mode) {
    static int (*real_at)(int, const char *, int, ...);
    if (!real_at) real_at = dlsym(RTLD_NEXT, sc);
    if (in_hook) return real_at(dirfd, path, flags, mode);
    in_hook = 1;
    int rc = (is_write_flags(flags) && gate_at(sc, path, dirfd) < 0) ? -1 : real_at(dirfd, path, flags, mode);
    in_hook = 0;
    return rc;
}

int openat(int dirfd, const char *path, int flags, ...) {
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return openat_common("openat", dirfd, path, flags, mode);
}

int openat64(int dirfd, const char *path, int flags, ...) {
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return openat_common("openat64", dirfd, path, flags, mode);
}

int rename(const char *oldpath, const char *newpath) {
    RESOLVE(rename);
    if (in_hook) return real(oldpath, newpath);
    in_hook = 1;
    int rc = (gate("rename-dst", newpath) < 0) ? -1 : real(oldpath, newpath);
    in_hook = 0;
    return rc;
}

int renameat(int oldfd, const char *oldpath, int newfd, const char *newpath) {
    RESOLVE(renameat);
    if (in_hook) return real(oldfd, oldpath, newfd, newpath);
    in_hook = 1;
    int rc = (gate("renameat-dst", newpath) < 0) ? -1 : real(oldfd, oldpath, newfd, newpath);
    in_hook = 0;
    return rc;
}

/* stdio and misc write entry points that bypass the exported open(2) symbol. */
int creat(const char *path, mode_t mode) {
    RESOLVE(creat);
    if (in_hook) return real(path, mode);
    in_hook = 1;
    int rc = (gate("creat", path) < 0) ? -1 : real(path, mode);
    in_hook = 0;
    return rc;
}

FILE *fopen(const char *path, const char *mode) {
    RESOLVE(fopen);
    if (in_hook) return real(path, mode);
    in_hook = 1;
    FILE *fp = (is_write_mode(mode) && gate("fopen", path) < 0) ? NULL : real(path, mode);
    in_hook = 0;
    return fp;
}

FILE *fopen64(const char *path, const char *mode) {
    RESOLVE(fopen64);
    if (in_hook) return real(path, mode);
    in_hook = 1;
    FILE *fp = (is_write_mode(mode) && gate("fopen64", path) < 0) ? NULL : real(path, mode);
    in_hook = 0;
    return fp;
}

FILE *freopen(const char *path, const char *mode, FILE *stream) {
    RESOLVE(freopen);
    if (in_hook) return real(path, mode, stream);
    in_hook = 1;
    FILE *fp = (is_write_mode(mode) && gate("freopen", path) < 0) ? NULL : real(path, mode, stream);
    in_hook = 0;
    return fp;
}

int truncate(const char *path, off_t length) {
    RESOLVE(truncate);
    if (in_hook) return real(path, length);
    in_hook = 1;
    int rc = (gate("truncate", path) < 0) ? -1 : real(path, length);
    in_hook = 0;
    return rc;
}

int unlink(const char *path) {
    RESOLVE(unlink);
    if (in_hook) return real(path);
    in_hook = 1;
    int rc = (gate("unlink", path) < 0) ? -1 : real(path);
    in_hook = 0;
    return rc;
}

int unlinkat(int dirfd, const char *path, int flags) {
    RESOLVE(unlinkat);
    if (in_hook) return real(dirfd, path, flags);
    in_hook = 1;
    int rc = (gate_at("unlinkat", path, dirfd) < 0) ? -1 : real(dirfd, path, flags);
    in_hook = 0;
    return rc;
}

int remove(const char *path) {
    RESOLVE(remove);
    if (in_hook) return real(path);
    in_hook = 1;
    int rc = (gate("remove", path) < 0) ? -1 : real(path);
    in_hook = 0;
    return rc;
}
