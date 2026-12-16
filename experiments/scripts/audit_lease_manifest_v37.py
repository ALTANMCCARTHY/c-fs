#!/usr/bin/env python3
"""Independently reread every v0.37 concurrent/TTL member and evidence boundary."""
import hashlib, json, os, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(value is None for key, value in d.items() if key != 'execution_ready') and d.get('execution_ready') is False


def main():
    rows = [json.loads(x) for x in MAN.read_text().splitlines() if x.strip()]
    by = {r['path']: r for r in rows}
    actual = {}
    for base, dirs, files in os.walk(FORMAL):
        dirs.sort()
        for name in sorted(files):
            p = Path(base) / name
            if p in {MAN, AUD} or not p.is_file() or p.is_symlink():
                continue
            tier = 'development_or_failed_layout_preserved' if ('failed' in name or 'before_v37' in name) else 'mechanism_real_writer_and_isolated_candidate'
            actual[p.relative_to(ROOT).as_posix()] = {'path': p.relative_to(ROOT).as_posix(),
                'bytes': p.stat().st_size, 'sha256': sha(p), 'evidence_tier': tier}
    v = json.loads(VAL.read_text()); a = json.loads(AUDIT.read_text()); sem = json.loads(AUD.read_text())
    dev1 = json.loads((ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl_dev_01/validation.json').read_text())
    dev2 = json.loads((ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl_dev_02/validation.json').read_text())
    dev3 = json.loads((ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl_dev_03/validation.json').read_text())
    full = ROOT / 'campaign/logs/full-suite-43.log'
    paper = json.loads((ROOT.parent / 'paper/.preview/v37_audit.json').read_text())
    raw = [json.loads(line) for line in RAW.read_text().splitlines() if line]
    attempts = [x for r in raw for x in r['attempts']]
    outcomes = Counter(x['outcome'] for x in attempts)
    ttl = [r for r in raw if r['matrix'] == 'ttl']
    cells = [cell for variant in v['performance']['variants'].values() for operations in variant.values() for cell in operations.values()]
    checks = [
        ('unique_manifest_paths', len(rows) == len(by)),
        ('complete_exact_members', by == actual),
        ('semantic_pass', sem['passed'] and all(c['pass'] for c in sem['checks'])),
        ('formal_validation_current', sha(VAL) == '521be5b04f0c54dbe0e1fcff2afb382b698e1e57cffb7e19dce0c5bb222327fc'),
        ('independent_audit_current', sha(AUDIT) == '4e3251bea7b390b9ddef224aa2c1f6c382786ad3beaf5194799d698faae01286'),
        ('preregistration_current', sha(FORMAL / 'PREREGISTRATION.json') == '2bcded7887adf5449ea75e2cfd9e707d27dfd1886f622895dbab942ef57147e1'),
        ('counts_8937_35', v['checks_passed'] == v['checks_total'] == 8937 and a['checks_passed'] == a['checks_total'] == 35),
        ('raw_744_hash', len(raw) == 744 and sha(RAW) == '6737a23f81b9f35261156295e0404adf4f9e2df0f6d71af26ad2e32fb9f23ac8'),
        ('driver_snapshot', sha(ROOT / 'pipeline/lease_crossowner_nonopen_concurrency_ttl.py') == 'a2cee4e86713b8b34f2c8ab1c031c0798b1e23378d0f6f6eb00fed0cafa40260' == sha(FORMAL / 'driver_snapshot.py')),
        ('audit_snapshot', sha(ROOT / 'pipeline/lease_crossowner_nonopen_concurrency_ttl_audit.py') == '715271f263a564b9530f5ed7a6ae24036ff62aa1eb9d708a14dc1b43d6ffd145' == sha(FORMAL / 'audit_snapshot.py')),
        ('test_snapshot', sha(ROOT / 'tests/test_lease_crossowner_nonopen_concurrency_ttl.py') == 'eea4db129de44165ee0aed6dd31becfe8d905c5ee9bfc9835bdf2597a367a524'),
        ('attempt_outcomes', len(attempts) == 2232 and outcomes == Counter({'correct_admission': 1328, 'stale_occ_backpressure': 688, 'true_refusal': 216})),
        ('ttl_semantics', len(ttl) == 56 and all([x['outcome'] for x in r['attempts']] == ['true_refusal', 'true_refusal', 'correct_admission'] and r['final_sha256']['early'] == r['final_sha256']['pending'] != r['final_sha256']['late'] for r in ttl)),
        ('candidate_unpromoted', len(v['candidate_builds']) == 6 and all(not m['promoted'] and m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] for m in v['candidate_builds']) and v['promoted'] is False),
        ('original_assets_frozen', all(sha(Path(m[key])) == m[f'{key}_sha256'] for m in v['candidate_builds'] for key in ('original_c', 'original_so', 'candidate_c', 'candidate_so'))),
        ('development_retained', (dev1['status'], dev1['raw_runs']) == ('failed', 14) and (dev2['status'], dev2['checks_passed'], dev2['checks_total']) == ('passed', 153, 153) and (dev3['status'], dev3['checks_passed'], dev3['checks_total']) == ('passed', 573, 573)),
        ('timing_48_holm_and_signals', len(cells) == 48 and all(cell['pairs'] == 6 and cell['holm']['adjusted_p'] == 1.0 for cell in cells) and sum(cell['mean_delta_95ci'][0] * cell['mean_delta_95ci'][1] > 0 for cell in cells) == 4 and not any(cell['sign_flip']['p_two_sided'] < .05 for cell in cells)),
        ('full_suite_239', 'Ran 239 tests in 151.250s' in full.read_text() and sha(full) == 'f7f608fd272dbf2818439df1f65b1c0c11f29c962c7887cd4b4393f071e2e55b'),
        ('paper_audit_current', paper['passed'] == paper['total'] == 44 and paper['pdf_sha256'] == 'dce6550ef7f064afa1792d748aeb4d3dd4c7d043d6c80c83a47a62fe121e6c4a'),
        ('real_agent_null', agent_null(v['real_agent']) and agent_null(a['real_agent'])),
    ]
    report = {'schema': 'nonopen-concurrency-ttl-manifest-independent-audit-v1', 'version': '0.37',
              'status': 'passed' if all(x for _, x in checks) else 'failed', 'members': len(rows),
              'checks_passed': sum(x for _, x in checks), 'checks_total': len(checks),
              'checks': [{'name': n, 'pass': ok} for n, ok in checks]}
    print(json.dumps(report, indent=2)); raise SystemExit(0 if report['status'] == 'passed' else 1)


if __name__ == '__main__':
    if not MAN.is_file():
        sys.exit('missing manifest')
    main()
