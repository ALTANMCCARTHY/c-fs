"""Controlled lifetime/commit ablations, explicit retry, and build robustness.

All workloads are real local processes using the LD_PRELOAD COW symbol gate.
Failures in ablated variants are intentional treatment outcomes, not LLM Agent
results. The stable source is never modified by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

from pipeline import adversarial
from pipeline.adversarial import CONFLICT, crash_case, concurrent_compatible, fork_case
from pipeline.granularity import BASE

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261207
STABLE_C = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.c'
STABLE_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'

RETRY_WRITER = r'''
import json, os, sys
path, payload = sys.argv[1], sys.argv[2].encode('latin1')
fd = os.open(path, os.O_WRONLY)
os.lseek(fd, 0, 0)
os.write(fd, payload)
try:
    os.close(fd); error = None
except OSError as e:
    error = e.errno
print(json.dumps({'close_error': error}))
'''

CLONE_VFORK_WRITER = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 4) return 64;
    const char *mode = argv[1], *path = argv[2], *payload = argv[3];
    int fd = open(path, O_WRONLY);
    if (fd < 0) { perror("open"); return 65; }
    int a[2], b[2];
    if (pipe(a) || pipe(b)) return 66;
    int parent_error = 0, child_error = 0;
    pid_t pid;
    if (!strcmp(mode, "clone")) {
        /* Deliberately bypass libc fork(): writes still use ordinary libc. */
        pid = (pid_t)syscall(SYS_clone, SIGCHLD, 0, NULL, NULL, 0);
    } else if (!strcmp(mode, "vfork")) {
        pid = vfork();
    } else return 64;
    if (pid < 0) { perror(mode); return 67; }
    if (pid == 0) {
        close(a[1]); close(b[0]);
        char c;
        if (!strcmp(mode, "clone")) (void)!read(a[0], &c, 1);
        lseek(fd, 0, SEEK_SET);
        size_t n = strlen(payload);
        ssize_t done = write(fd, payload, n);
        if (done != (ssize_t)n) _exit(70);
        if (close(fd) < 0) child_error = errno;
        if (!strcmp(mode, "clone")) {
            char out[128];
            int m = snprintf(out, sizeof out, "{\"close_error\":%d}", child_error);
            (void)!write(b[1], out, (size_t)m);
        }
        _exit(child_error ? 0 : 0);
    }
    close(a[0]); close(b[1]);
    if (!strcmp(mode, "clone")) {
        if (close(fd) < 0) parent_error = errno;
        (void)!write(a[1], "x", 1);
        char buf[128] = {0};
        ssize_t n = read(b[0], buf, sizeof buf - 1);
        if (n > 0) sscanf(buf, "{\"close_error\":%d}", &child_error);
    } else {
        /* vfork shares the address space, so child_error is already updated. */
        if (close(fd) < 0 && errno != EBADF) parent_error = errno;
    }
    int status = 0;
    waitpid(pid, &status, 0);
    printf("{\"parent_close_error\":%d,\"child_close_error\":%d,\"child_status\":%d}\n",
           parent_error, child_error, status);
    return 0;
}
'''


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def compile_so(source: str, c_path: Path, so_path: Path, opt: str, log_path: Path) -> dict:
    c_path.parent.mkdir(parents=True, exist_ok=True)
    c_path.write_text(source)
    cmd = ['gcc', '-shared', '-fPIC', f'-{opt}', '-Wall', '-Wextra', '-o', str(so_path), str(c_path), '-ldl']
    started = time.monotonic()
    p = subprocess.run(cmd, capture_output=True, text=True)
    log_path.write_text('COMMAND ' + json.dumps(cmd) + '\nRETURNCODE ' + str(p.returncode) + '\nSTDOUT\n' + p.stdout + '\nSTDERR\n' + p.stderr)
    if p.returncode:
        raise RuntimeError(f'build failed: {log_path}')
    return {'command': cmd, 'opt': opt, 'source': str(c_path), 'binary': str(so_path),
            'source_sha256': digest(c_path), 'binary_sha256': digest(so_path),
            'build_seconds': time.monotonic() - started, 'build_log': str(log_path),
            'compiler_warning_count': sum('warning:' in line for line in p.stderr.splitlines())}


def use_gate(path: Path) -> None:
    adversarial.SYMBOL_SO = path


def stable_row(out: Path, opt: str, so: Path) -> dict:
    use_gate(so)
    return {
        'opt': opt,
        'fork_contained': (lambda r: r['target_is_base'] and not r['shadow_leftovers'])(fork_case(out, 'fork-conflict', CONFLICT)),
        'fork_compatible': (lambda r: r['target_is_payload'] and not r['shadow_leftovers'])(fork_case(out, 'fork-compatible', BASE.replace('return a + b', 'return b + a'))),
        'occ_safe': (lambda r: not r['silent_lost_update'] and '11' in r['close_results'])(concurrent_compatible(out)),
        'crash_reaped': (lambda r: r['target_unchanged_after_reaper'] and not r['post_reaper']['shadow_leftovers'])(crash_case(out, reap=True)),
    }


def apply_independent_edit(text: str, idx: int) -> str:
    if idx == 0:
        return text.replace('return x * 2', 'return x + x') if 'return x + x' not in text else text
    return text if 'independent compatible comment' in text else text + '\n# independent compatible comment\n'


def edit_present(text: str, idx: int) -> bool:
    return ('return x + x' in text) if idx == 0 else ('independent compatible comment' in text)


def retry_case(out: Path, order: tuple[int, int]) -> dict:
    use_gate(STABLE_SO)
    initial = concurrent_compatible(out, order)
    work = out / 'concurrent-compatible'
    target = work / 'target.py'
    close_results = initial['close_results']
    stale_indices = [i for i, value in enumerate(close_results) if value == '11']
    row = {'release_order': list(order), 'initial_close_results': close_results,
           'initial_silent_lost_update': initial['silent_lost_update'],
           'initial_reject_records': initial['reject_records'], 'initial_audit': initial['audit'],
           'stale_indices': stale_indices}
    if len(stale_indices) != 1:
        row.update(retry_attempted=False, retry_applied=False,
                   successful_retry_committed_new_edit=False)
        return row
    idx = stale_indices[0]
    latest = target.read_text()
    before_sha = hashlib.sha256(latest.encode()).hexdigest()
    candidate = apply_independent_edit(latest, idx)
    started = time.monotonic()
    p = subprocess.run([sys.executable, '-c', RETRY_WRITER, str(target),
                        candidate.encode('latin1').decode('latin1')],
                       env=adversarial.env(work), capture_output=True, text=True, timeout=30)
    elapsed_ms = (time.monotonic() - started) * 1000
    final = target.read_text()
    final_sha = hashlib.sha256(final.encode()).hexdigest()
    try:
        retry_report = json.loads(p.stdout)
    except json.JSONDecodeError:
        retry_report = {}
    close_error = retry_report.get('close_error', 'missing')
    stale_absent_before = not edit_present(latest, idx)
    stale_present_after = edit_present(final, idx)
    other_present_after = edit_present(final, 1 - idx)
    success = (p.returncode == 0 and close_error is None and stale_absent_before
               and stale_present_after and other_present_after and before_sha != final_sha)
    row.update(
        retry_attempted=True,
        retry_action={'stale_index': idx,
                      'operation': 'replace return x * 2 with return x + x' if idx == 0 else 'append independent compatible comment',
                      'input_base_sha256': before_sha,
                      'candidate_sha256': hashlib.sha256(candidate.encode()).hexdigest()},
        retry_writer_rc=p.returncode,
        retry_close_error=close_error,
        retry_writer_stdout=p.stdout.strip(),
        retry_writer_stderr=p.stderr[-1000:],
        retry_process_wall_ms=elapsed_ms,
        before_retry_target_sha256=before_sha,
        before_retry_target_text=latest,
        stale_edit_absent_before_retry=stale_absent_before,
        stale_edit_present_after_retry=stale_present_after,
        other_edit_present_after_retry=other_present_after,
        retry_applied=(stale_present_after and other_present_after),
        successful_retry_committed_new_edit=success,
        final_target_sha256=final_sha,
        final_target_text=final,
        evidence='the stale writer rereads the latest target, reapplies its previously absent edit, and must return close_error=null; no automatic merge',
    )
    return row


def export_retry_final_evidence(out: Path, retry_rows: list[dict]) -> Path:
    """Export the complete initial/retry/final trace without altering raw JSONL."""
    path = out / 'retry_final.jsonl'
    with path.open('w', encoding='utf-8') as f:
        for i, row in enumerate(retry_rows):
            final = (out / 'retry' / f'round_{i:02d}' / 'concurrent-compatible' / 'target.py').read_text()
            sha = hashlib.sha256(final.encode()).hexdigest()
            before_sha = hashlib.sha256(row.get('before_retry_target_text', '').encode()).hexdigest()
            if row.get('final_target_sha256') != sha or row.get('before_retry_target_sha256') != before_sha:
                raise RuntimeError(f'retry evidence hash mismatch in round {i}')
            record = {
                'round': i, 'stale_indices': row['stale_indices'], 'release_order': row['release_order'],
                'initial_close_results': row['initial_close_results'],
                'initial_reject_records': row['initial_reject_records'], 'initial_audit': row['initial_audit'],
                'retry_action': row.get('retry_action'), 'retry_writer_process_rc': row.get('retry_writer_rc'),
                'retry_close_error': row.get('retry_close_error'),
                'retry_writer_stdout': row.get('retry_writer_stdout'),
                'retry_writer_stderr': row.get('retry_writer_stderr'),
                'before_retry_target_sha256': before_sha,
                'before_retry_target_text': row.get('before_retry_target_text'),
                'stale_edit_absent_before_retry': row.get('stale_edit_absent_before_retry'),
                'stale_edit_present_after_retry': row.get('stale_edit_present_after_retry'),
                'other_edit_present_after_retry': row.get('other_edit_present_after_retry'),
                'successful_retry_committed_new_edit': row.get('successful_retry_committed_new_edit'),
                'final_target_sha256': sha, 'final_target_text': final,
                'retry_process_wall_ms': row.get('retry_process_wall_ms'),
            }
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    return path


def clone_vfork_case(binary: Path, out: Path, mode: str, payload: str) -> dict:
    use_gate(STABLE_SO)
    work, target = adversarial.fresh(out, f'{mode}-conflict')
    p = subprocess.run([str(binary), mode, str(target), payload], env=adversarial.env(work),
                       capture_output=True, text=True, timeout=30)
    final = target.read_text()
    return {'mode': mode, 'writer_rc': p.returncode, 'writer_stdout': p.stdout.strip(),
            'writer_stderr': p.stderr[-1000:], 'target_is_base': final == BASE,
            'target_is_payload': final == payload, 'target_changed': final != BASE,
            **adversarial.artifacts(work)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--repeats', type=int, default=30)
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'robustness')
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    stable_source = STABLE_C.read_text()

    no_occ_source = stable_source.replace('} else if (!files_equal(entry.target, entry.base)) {', '} else if (0) {')
    no_shared_needle = 'if (shadows[g].active && shadows[g].shared_refs)\n            __sync_add_and_fetch(shadows[g].shared_refs, 1);'
    no_shared_source = stable_source.replace(no_shared_needle, 'if (0)\n            __sync_add_and_fetch(shadows[g].shared_refs, 1);', 1)
    if no_occ_source == stable_source or no_shared_source == stable_source:
        raise RuntimeError('ablation substitution did not match; refusing to run a fake ablation')

    builds = {}
    for name, source, opt in (
        ('stable_O0', stable_source, 'O0'), ('stable_O2', stable_source, 'O2'), ('stable_O3', stable_source, 'O3'),
        ('no_shared_refs', no_shared_source, 'O2'), ('no_occ', no_occ_source, 'O2')):
        builds[name] = compile_so(source, out / 'build' / f'{name}.c', out / 'build' / f'{name}.so', opt,
                                  out / 'build' / f'{name}.log')
    payload_c = out / 'build' / 'clone_vfork_writer.c'
    payload_bin = out / 'build' / 'clone_vfork_writer'
    payload_c.write_text(CLONE_VFORK_WRITER)
    cmd = ['gcc', '-O2', '-Wall', '-Wextra', '-o', str(payload_bin), str(payload_c)]
    pp = subprocess.run(cmd, capture_output=True, text=True)
    (out / 'build' / 'clone_vfork_writer.log').write_text('COMMAND ' + json.dumps(cmd) + '\nRETURNCODE ' + str(pp.returncode) + '\n' + pp.stdout + pp.stderr)
    if pp.returncode:
        raise RuntimeError('clone/vfork payload build failed')

    raw_path = out / 'raw.jsonl'
    optimization_rows, ablation_rows, retry_rows, boundary_rows = [], [], [], []
    with raw_path.open('w', encoding='utf-8') as raw:
        def emit(kind: str, row: dict) -> None:
            raw.write(json.dumps({'kind': kind, **row}, ensure_ascii=False) + '\n')
            raw.flush()

        for opt in ('O0', 'O2', 'O3'):
            name = f'stable_{opt}'
            row = stable_row(out / 'optimization' / opt, opt, Path(builds[name]['binary']))
            optimization_rows.append(row)
            emit('optimization', row)

        for i in range(args.repeats):
            work = out / 'ablations' / f'round_{i:02d}'
            order = (0, 1) if rng.random() < 0.5 else (1, 0)
            use_gate(STABLE_SO)
            stable = {
                'fork_conflict': fork_case(work / 'stable', 'fork-conflict', CONFLICT),
                'concurrent_compatible': concurrent_compatible(work / 'stable', order),
                'sigkill_orphan': crash_case(work / 'stable', reap=True),
            }
            use_gate(Path(builds['no_shared_refs']['binary']))
            ns = fork_case(work / 'no_shared_refs', 'fork-conflict', CONFLICT)
            use_gate(Path(builds['no_occ']['binary']))
            no = concurrent_compatible(work / 'no_occ', order)
            use_gate(STABLE_SO)
            nr = crash_case(work / 'no_reaper', reap=False)
            ab = {'round': i, 'release_order': list(order), 'stable': stable,
                  'no_shared_refs': ns, 'no_occ': no, 'no_reaper': nr}
            ablation_rows.append(ab)
            emit('ablation', ab)

            rr = retry_case(out / 'retry' / f'round_{i:02d}', (0, 1) if rng.random() < 0.5 else (1, 0))
            retry_rows.append(rr)
            emit('retry', rr)

            bc = clone_vfork_case(payload_bin, out / 'boundary' / f'round_{i:02d}', 'clone', CONFLICT)
            bv = clone_vfork_case(payload_bin, out / 'boundary' / f'round_{i:02d}', 'vfork', CONFLICT)
            br = {'round': i, 'clone': bc, 'vfork': bv}
            boundary_rows.append(br)
            emit('boundary', br)
            (out / 'progress.json').write_text(json.dumps({'completed': i + 1, 'repeats': args.repeats}) + '\n')

    use_gate(STABLE_SO)
    retry_times = [r['retry_process_wall_ms'] for r in retry_rows if r.get('retry_attempted')]
    retry_final_evidence = export_retry_final_evidence(out, retry_rows)
    summary = {
        'schema': 1, 'seed': SEED, 'repeats': args.repeats,
        'python': platform.python_version(), 'platform': platform.platform(),
        'gcc': subprocess.check_output(['gcc', '--version'], text=True).splitlines()[0],
        'clang_available': shutil.which('clang') is not None,
        'stable_source_sha256': digest(STABLE_C), 'stable_binary_sha256': digest(STABLE_SO),
        'clone_vfork_payload_source_sha256': digest(payload_c), 'clone_vfork_payload_binary_sha256': digest(payload_bin),
        'builds': builds,
        'optimization': {
            'rows': optimization_rows,
            'all_checks_passed': all(all(v for k, v in r.items() if k != 'opt') for r in optimization_rows),
        },
        'ablations': {
            'stable_target_changed': sum(r['stable']['fork_conflict']['target_changed'] for r in ablation_rows),
            'stable_silent_lost_update': sum(r['stable']['concurrent_compatible']['silent_lost_update'] for r in ablation_rows),
            'stable_shadow_left_after_reaper': sum(bool(r['stable']['sigkill_orphan']['post_reaper']['shadow_leftovers']) for r in ablation_rows),
            'no_shared_refs_target_changed': sum(r['no_shared_refs']['target_changed'] for r in ablation_rows),
            'no_occ_silent_lost_update': sum(r['no_occ']['silent_lost_update'] for r in ablation_rows),
            'no_reaper_shadow_left': sum(bool(r['no_reaper']['shadow_leftovers']) for r in ablation_rows),
            'no_reaper_target_preserved': sum(r['no_reaper']['target_unchanged'] for r in ablation_rows),
            'interpretation': 'Each round includes the stable gate and three one-safeguard removals; stable and no-OCC use the same release order. Bad ablated outcomes are expected treatment effects.',
        },
        'explicit_retry': {
            'single_initial_eagain': sum(len(r['stale_indices']) == 1 for r in retry_rows),
            'retry_applied_both_edits': sum(bool(r.get('retry_applied')) for r in retry_rows),
            'retry_writer_process_zero': sum(r.get('retry_writer_rc') == 0 for r in retry_rows),
            'retry_close_zero': sum(r.get('retry_close_error') is None for r in retry_rows),
            'successful_retry_committed_new_edit': sum(bool(r.get('successful_retry_committed_new_edit')) for r in retry_rows),
            'retry_process_wall_ms_median': statistics.median(retry_times) if retry_times else None,
            'retry_process_wall_ms_min': min(retry_times) if retry_times else None,
            'retry_process_wall_ms_max': max(retry_times) if retry_times else None,
            'final_target_evidence': str(retry_final_evidence),
            'scope': 'Two predeclared independent compatible edits only; application-driven retry from latest target, not automatic merging or general liveness proof.',
        },
        'process_creation_boundary': {
            'raw_SYS_clone_target_changed': sum(r['clone']['target_changed'] for r in boundary_rows),
            'raw_SYS_clone_contained': sum(r['clone']['target_is_base'] for r in boundary_rows),
            'libc_vfork_target_changed': sum(r['vfork']['target_changed'] for r in boundary_rows),
            'libc_vfork_contained': sum(r['vfork']['target_is_base'] for r in boundary_rows),
            'interpretation': 'SYS_clone deliberately bypasses the libc fork wrapper. vfork is measured separately and is not generalized beyond this payload.',
        },
        'evidence': 'mechanism-level real processes and real compiled gates; no LLM agents, no surrogate CIR/Delta/Pi',
    }
    (out / 'robustness.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
