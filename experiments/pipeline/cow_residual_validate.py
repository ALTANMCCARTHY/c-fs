"""Targeted semantic/fault/OCC regression for the instrumented COW gate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from pipeline import ast_cost_breakdown as cost
from pipeline import persistent_symbol as ps

ROOT = Path(__file__).resolve().parents[1]
PROFILED_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_profiled.so'

STALE_WRITER = r'''
import base64, json, os, sys, time
path, payload_b64, ready, release = sys.argv[1:]
payload = base64.b64decode(payload_b64)
fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
os.write(fd, payload)
with open(ready, 'w') as handle:
    handle.write('ready')
while not os.path.exists(release):
    time.sleep(0.001)
error = None
try:
    os.close(fd)
except OSError as exc:
    error = exc.errno
print(json.dumps({'close_errno': error}))
'''


def profile_rows(work: Path) -> list[dict]:
    path = work / 'profile.jsonl'
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def profile_check(work: Path, expected_errno: list[int]) -> dict:
    rows = profile_rows(work)
    closes = [r for r in rows if r.get('event') == 'close']
    return {'event_count': len(rows) == 2 * len(expected_errno),
            'close_errno_match': [r.get('errno') for r in closes] == expected_errno,
            'verdict_timed': all(r.get('verdict_ns', 0) > 0 for r in closes)}


def run_stale_retry(out: Path, socket_path: Path) -> dict:
    import base64
    work = out / 'stale-retry'
    base = cost.make_source(16)
    target = ps.prepare(work, base)
    candidates = [cost.make_source(16, i + 1, False) for i in range(2)]
    pending = []
    for idx, candidate in enumerate(candidates):
        ready = work / f'ready-{idx}'
        release = work / f'release-{idx}'
        payload = base64.b64encode(candidate.encode()).decode()
        proc = subprocess.Popen([sys.executable, '-c', STALE_WRITER, str(target), payload,
                                 str(ready), str(release)], env=ps.writer_env(work, socket_path),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pending.append((proc, ready, release))
    deadline = time.monotonic() + 20
    for proc, ready, _ in pending:
        while not ready.exists():
            if proc.poll() is not None:
                raise RuntimeError('stale writer exited before release')
            if time.monotonic() > deadline:
                raise TimeoutError('stale writer readiness timeout')
            time.sleep(0.002)
    reports = []
    for proc, _, release in pending:
        release.write_text('go')
        stdout, stderr = proc.communicate(timeout=30)
        reports.append({'report': json.loads(stdout), 'rc': proc.returncode, 'stderr_tail': stderr[-1000:]})
    after_first = target.read_text()
    retry_text = after_first + '\n# explicit stale retry\n'
    retry = ps.run_writer(work, target, retry_text, socket_path)
    final = target.read_text()
    checks = {
        'first_close_success': reports[0]['report'].get('close_errno') is None,
        'stale_close_eagain': reports[1]['report'].get('close_errno') == 11,
        'first_candidate_committed': after_first == candidates[0],
        'stale_candidate_not_committed': candidates[1] not in (after_first, final),
        'retry_close_success': retry['close_errno'] is None,
        'retry_explicitly_committed': final == retry_text,
        'one_stale_reject_then_clean_retry': retry['reject_records'] == 1,
        'no_leftovers': not retry['leftovers'],
    }
    return {'initial': reports, 'retry': retry, 'checks': checks, 'all_checks': all(checks.values())}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    ps.PERSISTENT_SO = PROFILED_SO
    original_writer_env = ps.writer_env
    def profiled_env(work: Path, socket_path: Path | None):
        env = original_writer_env(work, socket_path)
        env['WG_PROFILE'] = str(work / 'profile.jsonl')
        return env
    ps.writer_env = profiled_env
    result = {'metadata': {
        'profiled_c_sha256': ps.digest(PROFILED_SO.with_suffix('.c')),
        'profiled_so_sha256': ps.digest(PROFILED_SO),
        'persistent_so_sha256_unchanged': ps.digest(ROOT / 'cfs/symbol/writegate_symbol_persistent.so'),
        'server_sha256': ps.digest(ps.SERVER),
        'evidence': 'real profiled LD_PRELOAD/COW/socket/AST mechanism regression; no LLM agents'}}
    server = ps.Server(out, 'semantic')
    server.start()
    try:
        result['semantics'] = ps.run_semantics(out, server)
        result['stale_retry'] = run_stale_retry(out, server.socket)
    finally:
        server.stop()
    result['missing_socket'] = ps.run_missing_socket(out)
    result['missing_socket']['profile_checks'] = profile_check(out / 'missing-socket', [13])
    result['malformed_response'] = ps.run_malformed_response(out)
    result['malformed_response']['profile_checks'] = profile_check(out / 'malformed-response', [13])
    result['crash_recovery'] = ps.run_crash_recovery(out)
    result['crash_recovery']['profile_checks'] = profile_check(out / 'crash-recovery', [13, 0])
    result['all_checks'] = all([
        result['semantics']['all_checks'], result['stale_retry']['all_checks'],
        result['missing_socket']['all_checks'], all(result['missing_socket']['profile_checks'].values()),
        result['malformed_response']['all_checks'], all(result['malformed_response']['profile_checks'].values()),
        result['crash_recovery']['all_checks'], all(result['crash_recovery']['profile_checks'].values()),
    ])
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'all_checks': result['all_checks'],
                      'semantic_checks': result['semantics']['checks'],
                      'stale_retry': result['stale_retry']['checks'],
                      'missing_profile': result['missing_socket']['profile_checks'],
                      'malformed_profile': result['malformed_response']['profile_checks'],
                      'crash_profile': result['crash_recovery']['profile_checks'],
                      'out': str(out)}, ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
