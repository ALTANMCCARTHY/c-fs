#!/usr/bin/env python3
"""Fresh direct ACK3/ACK4 checks over all frozen ACK1--ACK3 matrices."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GROUPS = (
    ('ack1', ROOT / 'results' / 'ast_contract_semantics_ack1'),
    ('ack2', ROOT / 'results' / 'ast_decorator_semantics_ack2'),
    ('ack3', ROOT / 'results' / 'ast_nested_factory_ack3'),
)
ACK3 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'
ACK4 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    rows = []
    with tempfile.TemporaryDirectory(prefix='ack4-backward-compat-') as td:
        tmp = Path(td)
        for group, root in GROUPS:
            pre = json.loads((root / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
            for c in pre['cases']:
                old, new = tmp / 'old.py', tmp / 'new.py'
                old.write_text(c['before'], encoding='utf-8')
                new.write_text(c['after'], encoding='utf-8')
                runs = {}
                for arm, differ in (('ack3', ACK3), ('ack4', ACK4)):
                    p = subprocess.run([sys.executable, str(differ), str(old), str(new), c['symbol']],
                                       capture_output=True, text=True, timeout=30)
                    payload = json.loads(p.stdout.strip().splitlines()[-1])
                    runs[arm] = {'returncode': p.returncode, 'decision': payload.get('decision'),
                                 'changed_symbols': payload.get('changed_symbols'),
                                 'conflicts': payload.get('conflicts'), 'stderr': p.stderr}
                keys = ('returncode', 'decision', 'changed_symbols', 'conflicts')
                equivalent = all(runs['ack3'][k] == runs['ack4'][k] for k in keys)
                rows.append({'source_matrix': group, 'case': c['name'], 'family': c['family'],
                             'equivalent_to_ack3': equivalent, **runs})
    report = {
        'schema': 'ack4-backward-compat-v1',
        'source_preregistration_sha256': {g: sha(r / 'PREREGISTRATION.json') for g, r in GROUPS},
        'source_raw_sha256': {g: sha(r / 'runs.jsonl') for g, r in GROUPS},
        'ack3_diff_sha256': sha(ACK3), 'ack4_diff_sha256': sha(ACK4),
        'compatibility_checks': len(rows),
        'compatibility_passed': sum(r['equivalent_to_ack3'] for r in rows),
        'compatibility_scope': '17 ACK1 + 27 ACK2 + 28 ACK3 frozen scenarios; fresh direct ACK3/ACK4 executions, not additional gated writes',
        'rows': rows,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
        'ack4_promoted': False, 'real_agent_results': None,
    }
    out = ROOT / 'results' / 'ast_indirect_return_ack4_compat.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'rows'}, ensure_ascii=False, indent=2))
    if report['compatibility_passed'] != len(rows):
        for row in rows:
            if not row['equivalent_to_ack3']:
                print('MISMATCH', json.dumps(row, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
