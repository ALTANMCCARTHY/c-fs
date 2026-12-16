#!/usr/bin/env python3
"""Independently reread all v0.36 non-open members and evidence boundaries."""
import hashlib, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_crossowner_rowcount_nonopen'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
VERSION = 36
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
            actual[p.relative_to(ROOT).as_posix()] = {'path': p.relative_to(ROOT).as_posix(),
                'bytes': p.stat().st_size, 'sha256': sha(p),
                'evidence_tier': 'mechanism_real_writer_and_isolated_candidate'}
    v = json.loads(VAL.read_text()); a = json.loads(AUDIT.read_text()); sem = json.loads(AUD.read_text())
    dev = json.loads((ROOT / 'results/lease_crossowner_rowcount_nonopen_dev_01/validation.json').read_text())
    deva = json.loads((ROOT / 'results/lease_crossowner_rowcount_nonopen_dev_01/audit.json').read_text())
    probes = json.loads((ROOT / 'results/lease_crossowner_rowcount_nonopen_probe_01/probe.json').read_text())
    full = ROOT / 'campaign/logs/full-suite-41.log'
    raw = [json.loads(line) for line in RAW.read_text().splitlines() if line]
    core = [r for r in raw if r['matrix'] == 'core']
    mediated = [r for r in core if r['operation'] != 'hardlink']
    above = [r for r in mediated if r['family'].startswith('exact-') and r['configured_symbol_rows'] > 64]
    hardlinks = [r for r in core if r['operation'] == 'hardlink']
    cells = [cell for variant in v['performance']['variants'].values() for operations in variant.values() for cell in operations.values()]
    checks = [
        ('unique_manifest_paths', len(rows) == len(by)),
        ('complete_exact_members', by == actual),
        ('semantic_pass', sem['passed'] and all(c['pass'] for c in sem['checks'])),
        ('formal_validation_current', sha(VAL) == 'df39ec5c6097bccb6d9460f887a661ef7da99313db18e835f8c4102306e4b861'),
        ('independent_audit_current', sha(AUDIT) == '50fa134a94ec745ffb3205f662b62446893c615ff26289507834d6538b48e8d3'),
        ('preregistration_current', sha(FORMAL / 'PREREGISTRATION.json') == '362ac541951a1c131cf6ee7529268be5dc11f1710255c85a68bf51e6b0481561'),
        ('counts_5051_42', v['checks_passed'] == v['checks_total'] == 5051 and a['checks_passed'] == a['checks_total'] == 42),
        ('raw_1452_hash', len(raw) == 1452 and sha(RAW) == '794cdb8692836eb9202246236ad5ed4610eb97fb629827c90a6b5f4e9186dd16'),
        ('driver_snapshot', sha(ROOT / 'pipeline/lease_crossowner_rowcount_nonopen.py') == 'e7d80a3f5e9d093383741bf960f8eab849cfc9eac30393d4546acbd831cce089' == sha(FORMAL / 'driver_snapshot.py')),
        ('audit_snapshot', sha(ROOT / 'pipeline/lease_crossowner_rowcount_nonopen_audit.py') == '38653a8e57c89edea489363a15246d67dd42d2103708f39bcef9bb7b3b6cf029' == sha(FORMAL / 'audit_snapshot.py')),
        ('test_snapshot', sha(ROOT / 'tests/test_lease_crossowner_rowcount_nonopen.py') == '27ab00e85b37b0f4ddca2df33f040ae0d4259397341c8de58dbab2e5af65b7da'),
        ('core_outcomes', v['core_outcomes'] == {'correct_admission': 245, 'true_refusal': 105, 'overflow_refusal': 140, 'path_refusal': 70, 'documented_hardlink_bypass': 28, 'rows': 588, 'infrastructure_errors': 0}),
        ('above64_semantics', len(above) == 140 and sum(r['outcome'] == 'correct_admission' for r in above) == 70 and sum(r['outcome'] == 'true_refusal' for r in above) == 70 and all(r['active_symbol_union_chars'] == 1023 for r in above)),
        ('hardlink_bypass_evidence', len(hardlinks) == 28 and all(r['outcome'] == 'documented_hardlink_bypass' and r['alias_same_inode'] and r['alias_link_count'] >= 2 and r['alias_sha256'] == r['payload_sha256'] == r['final_sha256'] and not r['ast_invoked'] and not r['server_ast_invoked'] for r in hardlinks)),
        ('candidate_unpromoted', len(v['metadata']['candidate_builds']) == 6 and all(not m['promoted'] and m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] for m in v['metadata']['candidate_builds']) and v['promoted'] is False),
        ('original_assets_frozen', all(sha(Path(x['path'])) == x['sha256'] for x in v['metadata']['asset_hashes'].values())),
        ('development_and_probes_retained', dev['status'] == 'passed' and dev['checks_passed'] == dev['checks_total'] == 678 and dev['raw_runs'] == 119 and deva['checks_passed'] == deva['checks_total'] == 42 and isinstance(probes, list) and len(probes) == 6),
        ('timing_72_holm_and_signals', len(cells) == 72 and all(cell['pairs'] == 6 and cell['holm']['adjusted_p'] == 1.0 for cell in cells) and sum(cell['mean_delta_95ci'][0] > 0 or cell['mean_delta_95ci'][1] < 0 for cell in cells) == 8 and sum(cell['sign_flip']['p_two_sided'] < 0.05 for cell in cells) == 6),
        ('full_suite_228', 'Ran 228 tests in 140.653s' in full.read_text() and sha(full) == '6d7d085eea45d9ef91b10d90ca925acc90db27d6a95d8030009a6ee0e034811e'),
        ('real_agent_null', agent_null(v['real_agent_results']) and agent_null(a['real_agent_results'])),
    ]
    report = {'schema': 'nonopen-manifest-independent-audit-v1', 'version': f'0.{VERSION}',
              'status': 'passed' if all(x for _, x in checks) else 'failed', 'members': len(rows),
              'checks_passed': sum(x for _, x in checks), 'checks_total': len(checks),
              'checks': [{'name': n, 'pass': ok} for n, ok in checks]}
    print(json.dumps(report, indent=2)); raise SystemExit(0 if report['status'] == 'passed' else 1)


if __name__ == '__main__':
    if not MAN.is_file():
        sys.exit('missing manifest')
    main()
