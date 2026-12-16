#!/usr/bin/env python3
"""Fresh direct ACK2/ACK3 compatibility checks on frozen ACK1+ACK2 cases."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ACK1_ROOT = ROOT / 'results' / 'ast_contract_semantics_ack1'
ACK2_ROOT = ROOT / 'results' / 'ast_decorator_semantics_ack2'
ACK2 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py'
ACK3 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    groups = [('ack1', ACK1_ROOT), ('ack2', ACK2_ROOT)]
    rows = []
    with tempfile.TemporaryDirectory(prefix='ack3-backward-compat-') as td:
        tmp = Path(td)
        for group, root in groups:
            pre = json.loads((root / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
            for c in pre['cases']:
                old, new = tmp / 'old.py', tmp / 'new.py'
                old.write_text(c['before'], encoding='utf-8')
                new.write_text(c['after'], encoding='utf-8')
                runs = {}
                for arm, differ in (('ack2', ACK2), ('ack3', ACK3)):
                    p = subprocess.run([sys.executable, str(differ), str(old), str(new), c['symbol']], capture_output=True, text=True, timeout=30)
                    payload = json.loads(p.stdout.strip().splitlines()[-1])
                    runs[arm] = {'returncode': p.returncode, 'decision': payload.get('decision'),
                                 'changed_symbols': payload.get('changed_symbols'),
                                 'conflicts': payload.get('conflicts'), 'stderr': p.stderr}
                keys = ('returncode', 'decision', 'changed_symbols', 'conflicts')
                equivalent = all(runs['ack2'][k] == runs['ack3'][k] for k in keys)
                rows.append({'source_matrix': group, 'case': c['name'], 'family': c['family'],
                             'equivalent_to_ack2': equivalent, **runs})
    report = {
        'schema': 'ack3-backward-compat-v1',
        'ack1_preregistration_sha256': sha(ACK1_ROOT / 'PREREGISTRATION.json'),
        'ack1_raw_sha256': sha(ACK1_ROOT / 'runs.jsonl'),
        'ack2_preregistration_sha256': sha(ACK2_ROOT / 'PREREGISTRATION.json'),
        'ack2_raw_sha256': sha(ACK2_ROOT / 'runs.jsonl'),
        'ack2_diff_sha256': sha(ACK2), 'ack3_diff_sha256': sha(ACK3),
        'compatibility_checks': len(rows),
        'compatibility_passed': sum(r['equivalent_to_ack2'] for r in rows),
        'compatibility_scope': '17 frozen ACK1 plus 27 frozen ACK2 scenarios; fresh direct ACK2/ACK3 executions, no new gated writes and no full-regression claim',
        'rows': rows, 'full_propagation_completed': False,
        'full_regression_completed_for_ack3': False,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
        'real_agent_results': None,
    }
    out = ROOT / 'results' / 'ast_nested_factory_ack3_compat.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'rows'}, ensure_ascii=False, indent=2))
    if report['compatibility_passed'] != len(rows):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
