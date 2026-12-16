"""Export and validate complete per-attempt retry traces without rerunning writers.

attempts.jsonl stores before/candidate text and after-round SHA-256. The target
text after round r is exactly the before text of round r+1; for the last round
it is the final target text in raw.jsonl. This exporter materializes that text,
verifies every hash and verdict/reject-record correspondence, and never mutates
the original logs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--results', type=Path, default=ROOT / 'results' / 'retry_matrix')
    args = ap.parse_args()
    root = args.results.resolve()
    attempts_path = root / 'attempts.jsonl'
    raw_path = root / 'raw.jsonl'
    attempts = [json.loads(x) for x in attempts_path.read_text().splitlines() if x]
    raw_rows = [json.loads(x) for x in raw_path.read_text().splitlines() if x]
    finals = {(r['arm'], r['n'], r['repeat']): r for r in raw_rows}
    rounds = defaultdict(list)
    for event in attempts:
        rounds[(event['arm'], event['n'], event['repeat'], event['round'])].append(event)

    by_repeat = defaultdict(list)
    for key, events in rounds.items():
        by_repeat[key[:3]].append(key[3])
    after_text = {}
    for repeat_key, round_numbers in by_repeat.items():
        for number in round_numbers:
            key = (*repeat_key, number)
            if number + 1 in round_numbers:
                next_events = rounds[(*repeat_key, number + 1)]
                texts = {e['base_text'] for e in next_events}
                if len(texts) != 1:
                    raise RuntimeError(f'inconsistent next-round base texts: {repeat_key} round {number + 1}')
                text = texts.pop()
                derivation = 'next_round_base_text'
            else:
                text = finals[repeat_key]['final_target_text']
                derivation = 'raw_repeat_final_target_text'
            expected_sha = {e['final_target_sha256_after_round'] for e in rounds[key]}
            if len(expected_sha) != 1 or sha(text) not in expected_sha:
                raise RuntimeError(f'after-round hash mismatch: {key}')
            after_text[key] = (text, derivation)

    out_path = root / 'traces.jsonl'
    with out_path.open('w', encoding='utf-8') as out:
        for event in attempts:
            key = (event['arm'], event['n'], event['repeat'], event['round'])
            text, derivation = after_text[key]
            if sha(event['base_text']) != event['base_sha256']:
                raise RuntimeError(f'base hash mismatch: {key} writer {event["writer"]}')
            if sha(event['candidate_text']) != event['candidate_sha256']:
                raise RuntimeError(f'candidate hash mismatch: {key} writer {event["writer"]}')
            close_errno = event['close_errno']
            reasons = event['reject_reasons_this_attempt']
            if close_errno == 11 and 'close-stale-base' not in reasons:
                raise RuntimeError(f'EAGAIN lacks stale-base record: {key} writer {event["writer"]}')
            if close_errno == 13 and 'close-symbol' not in reasons:
                raise RuntimeError(f'EACCES lacks symbol-conflict record: {key} writer {event["writer"]}')
            if close_errno is None and reasons:
                raise RuntimeError(f'successful close unexpectedly has rejection: {key} writer {event["writer"]}')
            marker = (f'# independent compatible comment writer={event["writer"]}'
                      if not (event['arm'] == 'mixed_conflict' and event['writer'] == 0)
                      else 'def api(a, b, c):')
            if (marker in text) != event['own_edit_present_after_round']:
                raise RuntimeError(f'edit-presence mismatch: {key} writer {event["writer"]}')
            trace = dict(event)
            trace['final_target_text_after_round'] = text
            trace['after_text_derivation'] = derivation
            trace['attempt_kind'] = 'initial' if event['attempt_for_writer'] == 1 else 'retry'
            trace['trace_validation'] = 'base/candidate/after hashes, errno-record correspondence and edit presence verified'
            out.write(json.dumps(trace, ensure_ascii=False) + '\n')

    summary = {
        'schema': 1,
        'trace_count': len(attempts),
        'repeat_count': len(raw_rows),
        'all_hashes_and_verdict_records_validated': True,
        'input_attempts_sha256': digest(attempts_path),
        'input_raw_sha256': digest(raw_path),
        'traces_sha256': digest(out_path),
        'traces_path': str(out_path),
        'method': 'after-round text materialized from next-round base or final raw target and verified against stored after-round SHA-256; original logs unchanged',
        'evidence': 'post-processing of mechanism-level records; no new Agent results',
    }
    (root / 'trace_validation.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
