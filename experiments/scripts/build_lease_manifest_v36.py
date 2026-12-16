#!/usr/bin/env python3
"""Build a complete regular-file manifest for the v0.36 non-open directory."""
import hashlib, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_crossowner_rowcount_nonopen'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
VERSION = 36
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(value is None for key, value in d.items() if key != 'execution_ready') and d.get('execution_ready') is False


def semantic(v, a):
    dev = json.loads((ROOT / 'results/lease_crossowner_rowcount_nonopen_dev_01/validation.json').read_text())
    deva = json.loads((ROOT / 'results/lease_crossowner_rowcount_nonopen_dev_01/audit.json').read_text())
    probes = json.loads((ROOT / 'results/lease_crossowner_rowcount_nonopen_probe_01/probe.json').read_text())
    fig = json.loads((ROOT.parent / 'paper/figures/fig23_nonopen_alias.data.json').read_text())
    full = ROOT / 'campaign/logs/full-suite-41.log'
    raw = [json.loads(line) for line in RAW.read_text().splitlines() if line]
    core = [r for r in raw if r['matrix'] == 'core']
    mediated = [r for r in core if r['operation'] != 'hardlink']
    above = [r for r in mediated if r['family'].startswith('exact-') and r['configured_symbol_rows'] > 64]
    hardlinks = [r for r in core if r['operation'] == 'hardlink']
    cells = [cell for variant in v['performance']['variants'].values() for operations in variant.values() for cell in operations.values()]
    ci_exclusions = [cell for cell in cells if cell['mean_delta_95ci'][0] > 0 or cell['mean_delta_95ci'][1] < 0]
    raw_significant = [cell for cell in cells if cell['sign_flip']['p_two_sided'] < 0.05]
    expected_core = {'correct_admission': 245, 'true_refusal': 105, 'overflow_refusal': 140,
                     'path_refusal': 70, 'documented_hardlink_bypass': 28, 'rows': 588,
                     'infrastructure_errors': 0}
    checks = [
        ('status', v['status'] == 'passed' and a['status'] == 'passed'),
        ('formal_counts', v['checks_passed'] == v['checks_total'] == 5051 and a['checks_passed'] == a['checks_total'] == 42),
        ('raw_1452', v['raw_runs'] == 1452 and len(raw) == 1452),
        ('raw_hash', v['raw_runs_sha256'] == sha(RAW) == '794cdb8692836eb9202246236ad5ed4610eb97fb629827c90a6b5f4e9186dd16'),
        ('core_split', v['core_outcomes'] == expected_core),
        ('five_mediated_operations', len(mediated) == 560 and all(sum(r['operation'] == op for r in mediated) == 112 for op in ['pwrite', 'writev', 'pwritev', 'pwritev2', 'symlink']) and all(r['outcome_correct'] and r['reject_semantics_ok'] and r['layout_valid'] and r['alias_evidence_ok'] for r in core)),
        ('above64_exact_fit', len(above) == 140 and sum(r['outcome'] == 'correct_admission' for r in above) == 70 and sum(r['outcome'] == 'true_refusal' for r in above) == 70 and all(r['active_symbol_union_chars'] == 1023 for r in above)),
        ('hardlink_bypass_separate', len(hardlinks) == 28 and all(r['outcome'] == 'documented_hardlink_bypass' and r['alias_same_inode'] and not r['alias_is_symlink'] and r['alias_link_count'] >= 2 and r['alias_sha256'] == r['payload_sha256'] == r['final_sha256'] and not r['ast_invoked'] and not r['server_ast_invoked'] for r in hardlinks)),
        ('original_assets_frozen', all(sha(Path(x['path'])) == x['sha256'] for x in v['metadata']['asset_hashes'].values())),
        ('unpromoted_six', len(v['metadata']['candidate_builds']) == 6 and all(m['build_returncode'] == 0 and not m['promoted'] and m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] for m in v['metadata']['candidate_builds']) and v['promoted'] is False),
        ('timing_72_cells', len(cells) == 72 and all(cell['pairs'] == 6 and cell['sign_flip']['resamples'] == 10000 and cell['holm']['adjusted_p'] == 1.0 for cell in cells)),
        ('timing_unadjusted_signals_retained', len(ci_exclusions) == 8 and len(raw_significant) == 6),
        ('development_separate', dev['checks_passed'] == dev['checks_total'] == 678 and dev['raw_runs'] == 119 and deva['checks_passed'] == deva['checks_total'] == 42),
        ('six_probes', isinstance(probes, list) and len(probes) == 6 and all(r['outcome_correct'] and not r['infrastructure_error'] for r in probes)),
        ('figure_sources', fig['source_sha256'] == {'validation': sha(VAL), 'audit': sha(AUDIT), 'raw': sha(RAW), 'preregistration': sha(FORMAL / 'PREREGISTRATION.json'), 'full_suite': sha(full)}),
        ('full_suite_228', 'Ran 228 tests in 140.653s' in full.read_text() and sha(full) == '6d7d085eea45d9ef91b10d90ca925acc90db27d6a95d8030009a6ee0e034811e'),
        ('real_agent_null', agent_null(v['real_agent_results']) and agent_null(a['real_agent_results'])),
    ]
    return {'schema': 'nonopen-manifest-semantic-v1', 'version': f'0.{VERSION}',
            'passed': all(ok for _, ok in checks), 'checks': [{'name': n, 'pass': ok} for n, ok in checks]}


def main():
    v = json.loads(VAL.read_text()); a = json.loads(AUDIT.read_text())
    with MAN.open('w', encoding='utf-8') as f:
        for base, dirs, files in os.walk(FORMAL):
            dirs.sort()
            for name in sorted(files):
                p = Path(base) / name
                if p in {MAN, AUD} or not p.is_file() or p.is_symlink():
                    continue
                st = p.stat()
                f.write(json.dumps({'path': p.relative_to(ROOT).as_posix(), 'bytes': st.st_size,
                                    'sha256': sha(p), 'evidence_tier': 'mechanism_real_writer_and_isolated_candidate'},
                                   sort_keys=True) + '\n')
    with AUD.open('w', encoding='utf-8') as f:
        json.dump(semantic(v, a), f, indent=2); f.write('\n')
    print(json.dumps({'members': sum(1 for _ in MAN.open()), 'manifest_sha256': sha(MAN),
                      'audit_sha256': sha(AUD), 'semantic': json.loads(AUD.read_text())['passed']}, indent=2))


if __name__ == '__main__':
    if not VAL.is_file() or not AUDIT.is_file():
        sys.exit('missing non-open evidence')
    main()
