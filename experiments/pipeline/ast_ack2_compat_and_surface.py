#!/usr/bin/env python3
"""ACK2 backward-compatibility probe and source-level propagation inventory.

Compatibility executions are direct differ calls only, not new gated writes.
The inventory records exact source locators and hashes; it does not claim that
full propagation or the complete regression suite has been executed.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
ACK1_ROOT = ROOT / 'results' / 'ast_contract_semantics_ack1'
ACK1 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack1.py'
ACK2 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    pre = json.loads((ACK1_ROOT / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    rows = []
    with tempfile.TemporaryDirectory(prefix='ack2-backward-compat-') as td:
        tmp = Path(td)
        for c in pre['cases']:
            old, new = tmp / 'old.py', tmp / 'new.py'
            old.write_text(c['before'], encoding='utf-8')
            new.write_text(c['after'], encoding='utf-8')
            runs = {}
            for arm, differ in (('ack1', ACK1), ('ack2', ACK2)):
                p = subprocess.run([sys.executable, str(differ), str(old), str(new), c['symbol']], capture_output=True, text=True, timeout=30)
                payload = json.loads(p.stdout.strip().splitlines()[-1])
                runs[arm] = {'returncode': p.returncode, 'decision': payload.get('decision'),
                             'changed_symbols': payload.get('changed_symbols'),
                             'conflicts': payload.get('conflicts'), 'stderr': p.stderr}
            projection_keys = ('returncode', 'decision', 'changed_symbols', 'conflicts')
            equivalent = all(runs['ack1'][k] == runs['ack2'][k] for k in projection_keys)
            rows.append({'case': c['name'], 'family': c['family'], 'equivalent_to_ack1': equivalent, **runs})
    surface = []
    for base in (ROOT / 'pipeline', ROOT / 'tests', ROOT / 'cfs'):
        for path in sorted(base.rglob('*')):
            if not path.is_file() or path.suffix not in ('.py', '.c') or '__pycache__' in path.parts:
                continue
            text = path.read_text(encoding='utf-8', errors='replace')
            matches = []
            for lineno, line in enumerate(text.splitlines(), start=1):
                needles = [n for n in ('symbol_diff.py', 'WG_SYMBOL_DIFF') if n in line]
                if needles:
                    matches.append({'line': lineno, 'needles': needles, 'text': line.strip()})
            if matches:
                surface.append({'path': str(path.relative_to(PROJECT)), 'sha256': sha(path), 'matches': matches})
    report = {
        'schema': 'ack2-backward-compat-and-propagation-inventory-v1',
        'ack1_preregistration_sha256': sha(ACK1_ROOT / 'PREREGISTRATION.json'),
        'ack1_raw_sha256': sha(ACK1_ROOT / 'runs.jsonl'),
        'ack1_diff_sha256': sha(ACK1), 'ack2_diff_sha256': sha(ACK2),
        'compatibility_checks': len(rows),
        'compatibility_passed': sum(r['equivalent_to_ack1'] for r in rows),
        'compatibility_scope': '17 frozen ACK1 cases, fresh direct ACK1/ACK2 executions; no new gated writes and no full-regression claim',
        'rows': rows, 'propagation_surface_files': len(surface),
        'propagation_surface_references': sum(len(x['matches']) for x in surface),
        'propagation_surface': surface,
        'full_propagation_completed': False, 'full_regression_completed_for_ack2': False,
        'ack1_promoted': False, 'ack2_promoted': False, 'real_agent_results': None,
    }
    out = ROOT / 'results' / 'ast_decorator_semantics_ack2_compat.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('rows', 'propagation_surface')}, ensure_ascii=False, indent=2))
    if report['compatibility_passed'] != len(rows):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
