"""Bounded retry/liveness matrix for the real COW symbol gate.

Evidence class: mechanism-level experiments with real local processes, the
compiled LD_PRELOAD gate, and the real Python AST differ. No LLM agents or
surrogate CIR/Delta/Pi are involved.

The experiment deliberately separates:
* EAGAIN on a stale-but-compatible whole-file candidate (OCC backpressure);
* EACCES on an AST contract conflict (semantic refusal);
* unexpected close/process failures (infrastructure, not a semantic verdict);
* final committed bytes (the primary evidence, never process rc alone).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

from pipeline import adversarial
from pipeline.granularity import BASE
from pipeline.metrics import wilson_interval

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261207
ARMS = ('serial_compatible', 'concurrent_random', 'concurrent_pinned', 'mixed_conflict')
MAX_ATTEMPTS_PER_WRITER = 'N (one initial attempt plus at most N-1 retries)'

ATTEMPT_WRITER = r'''
import base64, json, os, sys, time
path, payload_b64, ready, release = sys.argv[1:]
payload = base64.b64decode(payload_b64)
fd = os.open(path, os.O_WRONLY)
os.lseek(fd, 0, 0)
view = memoryview(payload)
while view:
    n = os.write(fd, view)
    view = view[n:]
with open(ready, 'w') as f:
    f.write('ready')
while not os.path.exists(release):
    time.sleep(0.002)
try:
    os.close(fd)
    close_error = None
except OSError as exc:
    close_error = exc.errno
print(json.dumps({'close_error': close_error}))
'''


def sha_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def marker(idx: int) -> str:
    return f'# independent compatible comment writer={idx}'


def conflict_needle() -> str:
    return 'def api(a, b, c):'


def apply_edit(text: str, idx: int, conflict: bool) -> str:
    if conflict:
        if conflict_needle() in text:
            return text
        if 'def api(a, b):' not in text:
            raise RuntimeError('conflict edit cannot be replayed: expected current api signature is absent')
        return text.replace('def api(a, b):', conflict_needle(), 1)
    if marker(idx) in text:
        return text
    return text.rstrip('\n') + '\n' + marker(idx) + '\n'


def edit_present(text: str, idx: int, conflict: bool) -> bool:
    return conflict_needle() in text if conflict else marker(idx) in text


def reject_reasons(work: Path, pid: int) -> list[str]:
    reasons = []
    for path in sorted((work / 'rejects').glob('*.json')):
        try:
            row = json.loads(path.read_text())
        except Exception:
            continue
        if row.get('pid') == pid:
            reasons.append(str(row.get('syscall', row.get('reason', 'unknown'))))
    return reasons


def run_attempt(work: Path, target: Path, writers: list[int], release_order: list[int],
                candidates: dict[int, str], base_text: str, context: dict,
                attempts_file) -> tuple[list[dict], str]:
    """Open all candidates on one base, then release closes in a fixed order."""
    rows = []
    encoded = {i: base64.b64encode(candidates[i].encode()).decode() for i in writers}
    for idx in writers:
        ready = work / f'.attempt-{context["round"]}-writer-{idx}.ready'
        release = work / f'.attempt-{context["round"]}-writer-{idx}.release'
        ready.unlink(missing_ok=True)
        release.unlink(missing_ok=True)
        env = adversarial.env(work)
        env['WG_AGENT'] = f'B{idx}'
        p = subprocess.Popen([sys.executable, '-c', ATTEMPT_WRITER, str(target), encoded[idx],
                              str(ready), str(release)], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        rows.append({'writer': idx, 'p': p, 'ready': ready, 'release': release})
    try:
        for row in rows:
            deadline = time.monotonic() + 20
            while not row['ready'].exists():
                if row['p'].poll() is not None:
                    raise RuntimeError(f"writer {row['writer']} exited before ready: {row['p'].stderr.read()[-2000:]}")
                if time.monotonic() > deadline:
                    raise TimeoutError(f"writer {row['writer']} did not become ready")
                time.sleep(0.002)
        by_idx = {r['writer']: r for r in rows}
        for position, idx in enumerate(release_order):
            row = by_idx[idx]
            row['release'].write_text('go')
            row['stdout_text'], row['stderr_text'] = row['p'].communicate(timeout=30)
            row['release_position'] = position
    except Exception:
        for row in rows:
            row['release'].write_text('abort')
            if row['p'].poll() is None:
                row['p'].kill()
            row['p'].communicate()
        raise

    final_text = target.read_text()
    events = []
    for row in rows:
        idx = row['writer']
        p = row['p']
        try:
            report = json.loads(row.get('stdout_text', ''))
            close_error = report.get('close_error', 'missing')
        except json.JSONDecodeError:
            close_error = 'missing'
        reasons = reject_reasons(work, p.pid)
        event = {
            **context,
            'writer': idx,
            'writer_pid': p.pid,
            'release_position': row.get('release_position'),
            'release_order': release_order,
            'attempt_for_writer': context['attempt_numbers'][idx],
            'base_sha256': sha_text(base_text),
            'base_text': base_text,
            'candidate_sha256': sha_text(candidates[idx]),
            'candidate_text': candidates[idx],
            'writer_process_rc': p.returncode,
            'close_errno': close_error,
            'reject_reasons_this_attempt': reasons,
            'writer_stdout': row.get('stdout_text', '').strip(),
            'writer_stderr_tail': row.get('stderr_text', '')[-2000:],
            'final_target_sha256_after_round': sha_text(final_text),
            'own_edit_present_after_round': edit_present(final_text, idx, context['arm'] == 'mixed_conflict' and idx == 0),
        }
        events.append(event)
        attempts_file.write(json.dumps(event, ensure_ascii=False) + '\n')
    attempts_file.flush()
    return events, final_text


def repeat_case(out: Path, arm: str, n: int, repeat: int, attempts_file) -> dict:
    work, target = adversarial.fresh(out / 'work', f'{arm}_n{n}_r{repeat:03d}')
    seed = SEED + n * 100003 + repeat * 1009 + ARMS.index(arm) * 10000019
    rng = random.Random(seed)
    attempt_numbers = [0] * n
    histories = [[] for _ in range(n)]
    rounds_used = 0
    final_text = target.read_text()

    for round_idx in range(n):
        if arm == 'mixed_conflict':
            active = [i for i in range(n) if attempt_numbers[i] < n and
                      ((i == 0) or not edit_present(final_text, i, False))]
        else:
            active = [i for i in range(n) if attempt_numbers[i] < n and
                      not edit_present(final_text, i, False)]
        if not active:
            break
        if arm == 'serial_compatible':
            active = [active[0]]
            release_order = active[:]
        else:
            release_order = active[:]
            if arm == 'concurrent_random':
                rng.shuffle(release_order)
            elif arm == 'concurrent_pinned':
                release_order = [i for i in active if i != 0] + ([0] if 0 in active else [])
            elif arm == 'mixed_conflict':
                tail = [i for i in active if i != 0]
                rng.shuffle(tail)
                release_order = ([0] if 0 in active else []) + tail
        base_text = target.read_text()
        candidates = {i: apply_edit(base_text, i, arm == 'mixed_conflict' and i == 0) for i in active}
        for i in active:
            attempt_numbers[i] += 1
        context = {'arm': arm, 'n': n, 'repeat': repeat, 'round': round_idx,
                   'seed': seed, 'max_attempts_per_writer': n,
                   'attempt_numbers': attempt_numbers[:]}
        events, final_text = run_attempt(work, target, active, release_order, candidates,
                                         base_text, context, attempts_file)
        rounds_used += 1
        for event in events:
            histories[event['writer']].append(event)

    writer_rows = []
    for idx in range(n):
        is_conflict = arm == 'mixed_conflict' and idx == 0
        history = histories[idx]
        close_errors = [e['close_errno'] for e in history]
        committed = edit_present(final_text, idx, is_conflict)
        # The process return code is not a commit proxy. Errno 13 is counted as
        # a semantic refusal; stale EAGAIN and unexpected errors stay separate.
        semantic_refusals = sum(e['close_errno'] == 13 for e in history)
        writer_rows.append({
            'writer': idx,
            'is_conflict': is_conflict,
            'attempts': len(history),
            'close_successes': sum(e is None for e in close_errors),
            'eagain': sum(e == 11 for e in close_errors),
            'eacces': sum(e == 13 for e in close_errors),
            'unexpected_close_errors': sum(e not in (None, 11, 13) for e in close_errors),
            'semantic_false_refusals': 0 if is_conflict else semantic_refusals,
            'edit_present_final': committed,
            'starved_within_bound': (not is_conflict and not committed),
            'first_successful_close_attempt': next((k + 1 for k, e in enumerate(close_errors) if e is None), None),
            'history_close_errno': close_errors,
            'history_reject_reasons': [e['reject_reasons_this_attempt'] for e in history],
        })

    compatible = [w for w in writer_rows if not w['is_conflict']]
    conflicts = [w for w in writer_rows if w['is_conflict']]
    all_compatible_committed = all(w['edit_present_final'] for w in compatible)
    conflict_never_committed = all(w['close_successes'] == 0 and not w['edit_present_final'] for w in conflicts)
    row = {
        'arm': arm, 'n': n, 'repeat': repeat, 'seed': seed,
        'max_attempts_per_writer': n, 'rounds_used': rounds_used,
        'writer_rows': writer_rows,
        'compatible_writer_instances': len(compatible),
        'compatible_committed': sum(w['edit_present_final'] for w in compatible),
        'all_compatible_committed': all_compatible_committed,
        'starved_compatible_writers': sum(w['starved_within_bound'] for w in compatible),
        'compatible_attempts': sum(w['attempts'] for w in compatible),
        'compatible_close_successes': sum(w['close_successes'] for w in compatible),
        'compatible_eagain': sum(w['eagain'] for w in compatible),
        'compatible_semantic_false_refusals': sum(w['semantic_false_refusals'] for w in compatible),
        'compatible_unexpected_close_errors': sum(w['unexpected_close_errors'] for w in compatible),
        'conflict_writer_instances': len(conflicts),
        'conflict_attempts': sum(w['attempts'] for w in conflicts),
        'conflict_eacces': sum(w['eacces'] for w in conflicts),
        'conflict_eagain': sum(w['eagain'] for w in conflicts),
        'conflict_close_successes': sum(w['close_successes'] for w in conflicts),
        'conflict_never_committed': conflict_never_committed if conflicts else None,
        'conflict_signature_absent_final': conflict_needle() not in final_text if conflicts else None,
        'final_target_sha256': sha_text(final_text),
        'final_target_text': final_text,
        **adversarial.artifacts(work),
        'evidence': 'real processes, real compiled gate, real AST differ; close errno and final bytes; no LLM agents',
    }
    if arm == 'concurrent_pinned':
        row['pinned_writer_attempts'] = writer_rows[0]['attempts']
        row['pinned_writer_committed'] = writer_rows[0]['edit_present_final']
    return row


def bootstrap_ratio(rows: list[dict], numerator: str, denominator: str, seed: int,
                    samples: int = 4000) -> dict:
    den = sum(r[denominator] for r in rows)
    num = sum(r[numerator] for r in rows)
    if not rows or den == 0:
        return {'point': None, 'cluster_ci95': [None, None], 'clusters': len(rows)}
    rng = random.Random(seed)
    values = []
    for _ in range(samples):
        picked = [rows[rng.randrange(len(rows))] for _ in rows]
        d = sum(r[denominator] for r in picked)
        if d:
            values.append(sum(r[numerator] for r in picked) / d)
    values.sort()
    return {'point': num / den,
            'cluster_ci95': [values[int(0.025 * len(values))], values[int(0.975 * len(values))]],
            'clusters': len(rows), 'bootstrap_samples': samples}


def summarize(rows: list[dict]) -> dict:
    configs = []
    for arm in ARMS:
        for n in range(2, 9):
            selected = [r for r in rows if r['arm'] == arm and r['n'] == n]
            if not selected:
                continue
            successes = sum(r['all_compatible_committed'] for r in selected)
            lo, hi = wilson_interval(successes, len(selected))
            attempts = [w['attempts'] for r in selected for w in r['writer_rows'] if not w['is_conflict']]
            entry = {
                'arm': arm, 'n': n, 'repeats': len(selected),
                'compatible_writer_instances': sum(r['compatible_writer_instances'] for r in selected),
                'compatible_committed': sum(r['compatible_committed'] for r in selected),
                'all_compatible_committed_repeats': successes,
                'all_compatible_committed_repeats_wilson95': [lo, hi],
                'starved_compatible_writers': sum(r['starved_compatible_writers'] for r in selected),
                'compatible_attempts': sum(r['compatible_attempts'] for r in selected),
                'compatible_eagain': sum(r['compatible_eagain'] for r in selected),
                'occ_eagain_per_compatible_attempt': bootstrap_ratio(
                    selected, 'compatible_eagain', 'compatible_attempts', SEED + n + ARMS.index(arm) * 100),
                'semantic_false_refusals': sum(r['compatible_semantic_false_refusals'] for r in selected),
                'semantic_false_refusal_per_compatible_attempt': bootstrap_ratio(
                    selected, 'compatible_semantic_false_refusals', 'compatible_attempts', SEED + n + ARMS.index(arm) * 100 + 1),
                'unexpected_close_errors': sum(r['compatible_unexpected_close_errors'] for r in selected),
                'attempts_per_compatible_writer_median': statistics.median(attempts),
                'attempts_per_compatible_writer_max': max(attempts),
                'rounds_used_median': statistics.median(r['rounds_used'] for r in selected),
                'rounds_used_max': max(r['rounds_used'] for r in selected),
                'conflict_writer_instances': sum(r['conflict_writer_instances'] for r in selected),
                'conflict_never_committed_repeats': sum(bool(r['conflict_never_committed']) for r in selected),
                'conflict_eacces': sum(r['conflict_eacces'] for r in selected),
                'conflict_eagain': sum(r['conflict_eagain'] for r in selected),
                'conflict_close_successes': sum(r['conflict_close_successes'] for r in selected),
            }
            if arm == 'concurrent_pinned':
                entry['pinned_writer_attempts_min'] = min(r['pinned_writer_attempts'] for r in selected)
                entry['pinned_writer_attempts_median'] = statistics.median(r['pinned_writer_attempts'] for r in selected)
                entry['pinned_writer_attempts_max'] = max(r['pinned_writer_attempts'] for r in selected)
                entry['pinned_writer_all_committed'] = all(r['pinned_writer_committed'] for r in selected)
            configs.append(entry)
    return {'configs': configs}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'retry_matrix')
    ap.add_argument('--repeats', type=int, default=10)
    ap.add_argument('--ns', type=int, nargs='+', default=list(range(2, 9)))
    ap.add_argument('--arms', nargs='+', choices=ARMS, default=list(ARMS))
    ap.add_argument('--gate', type=Path, default=ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so')
    args = ap.parse_args()
    if args.repeats < 1 or any(n < 2 or n > 8 for n in args.ns):
        raise ValueError('requires repeats>=1 and every N in 2..8')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    adversarial.SYMBOL_SO = args.gate.resolve()
    gate_source = adversarial.SYMBOL_SO.with_suffix('.c')
    raw_path = out / 'raw.jsonl'
    attempts_path = out / 'attempts.jsonl'
    rows = []
    if raw_path.exists():
        rows = [json.loads(line) for line in raw_path.read_text().splitlines() if line.strip()]
    complete = {(r['arm'], r['n'], r['repeat']) for r in rows}
    config = {'seed': SEED, 'repeats': args.repeats, 'ns': args.ns, 'arms': args.arms,
              'command': [sys.executable, *sys.argv], 'gate': str(adversarial.SYMBOL_SO),
              'symbol_socket_configured': bool(os.environ.get('WG_SYMBOL_SOCKET')),
              'max_attempts_per_writer': MAX_ATTEMPTS_PER_WRITER}
    (out / 'config.json').write_text(json.dumps(config, indent=2) + '\n')

    with raw_path.open('a', encoding='utf-8') as raw, attempts_path.open('a', encoding='utf-8') as attempts:
        planned = {(arm, n, repeat) for arm in args.arms for n in args.ns
                   for repeat in range(args.repeats)}
        total = len(planned)
        done = len(complete & planned)
        for arm in args.arms:
            for n in args.ns:
                for repeat in range(args.repeats):
                    key = (arm, n, repeat)
                    if key in complete:
                        continue
                    row = repeat_case(out, arm, n, repeat, attempts)
                    rows.append(row)
                    complete.add(key)
                    raw.write(json.dumps(row, ensure_ascii=False) + '\n')
                    raw.flush()
                    done += 1
                    (out / 'progress.json').write_text(json.dumps({
                        'completed_this_invocation_and_prior': done, 'planned_total_for_invocation': total,
                        'last_completed': {'arm': arm, 'n': n, 'repeat': repeat},
                        'all_compatible_committed': row['all_compatible_committed'],
                        'conflict_never_committed': row['conflict_never_committed'],
                    }) + '\n')
                    print(json.dumps({'progress': done, 'total': total, 'arm': arm, 'n': n,
                                      'repeat': repeat, 'rounds': row['rounds_used'],
                                      'all_compatible_committed': row['all_compatible_committed'],
                                      'conflict_never_committed': row['conflict_never_committed']}), flush=True)

    # Summarize only completed repeat rows, never partial attempt logs.
    analysis = summarize(rows)
    summary = {
        'schema': 1, 'seed': SEED,
        'python': platform.python_version(), 'platform': platform.platform(),
        'stable_source_sha256': digest(ROOT / 'cfs' / 'symbol' / 'writegate_symbol.c'),
        'stable_binary_sha256': digest(ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'),
        'gate_path': str(adversarial.SYMBOL_SO),
        'gate_source_sha256': digest(gate_source),
        'gate_binary_sha256': digest(adversarial.SYMBOL_SO),
        'symbol_server_sha256': digest(ROOT / 'cfs' / 'symbol' / 'symbol_server.py'),
        'symbol_diff_sha256': digest(ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'),
        'harness_sha256': digest(Path(__file__).resolve()),
        'max_attempts_per_writer': MAX_ATTEMPTS_PER_WRITER,
        'completed_repeat_rows': len(rows),
        'raw_sha256': digest(raw_path),
        'attempts_sha256': digest(attempts_path),
        **analysis,
        'definitions': {
            'occ_eagain': 'A compatible candidate based on an older target is refused at close with EAGAIN; this is OCC backpressure, not an AST semantic false positive.',
            'semantic_false_refusal': 'A compatible writer receives EACCES (errno 13). Other unexpected errors are reported separately.',
            'starvation': 'A compatible edit remains absent after that writer has used N attempts. Expected conflict rejection is not counted as starvation.',
            'conflict_never_committed': 'The conflict writer has zero successful closes and its changed api signature is absent from final bytes.',
            'confidence_intervals': 'All-compatible repeat success uses Wilson 95% intervals. Attempt-level ratios use 4000 fixed-seed bootstrap resamples of whole repeats (clusters).',
        },
        'scope': 'Predeclared independent comment edits and one api signature conflict. Application-driven bounded retry from the latest target; no automatic three-way merge, no general liveness or starvation-freedom proof.',
        'evidence': 'mechanism-level only; real LLM Agent CIR/Delta/Pi/Pi_obs remain unmeasured',
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
