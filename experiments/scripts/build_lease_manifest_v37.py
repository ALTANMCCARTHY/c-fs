#!/usr/bin/env python3
"""Build a complete regular-file manifest for the v0.37 concurrent/TTL directory."""
import hashlib, json, os, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(value is None for key, value in d.items() if key != 'execution_ready') and d.get('execution_ready') is False


def semantic(v, a):
    dev1 = json.loads((ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl_dev_01/validation.json').read_text())
    dev2 = json.loads((ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl_dev_02/validation.json').read_text())
    dev3 = json.loads((ROOT / 'results/lease_crossowner_nonopen_concurrency_ttl_dev_03/validation.json').read_text())
    fig = json.loads((FORMAL / 'FIGURE_MANIFEST.json').read_text())
    paper = json.loads((ROOT.parent / 'paper/.preview/v37_audit.json').read_text())
    full = ROOT / 'campaign/logs/full-suite-43.log'
    raw = [json.loads(line) for line in RAW.read_text().splitlines() if line]
    attempts = [x for r in raw for x in r['attempts']]
    outcomes = Counter(x['outcome'] for x in attempts)
    matrices = Counter(r['matrix'] for r in raw)
    ttl = [r for r in raw if r['matrix'] == 'ttl']
    cells = [cell for variant in v['performance']['variants'].values() for operations in variant.values() for cell in operations.values()]
    checks = [
        ('status', v['status'] == 'passed' and a['status'] == 'passed'),
        ('formal_counts', v['checks_passed'] == v['checks_total'] == 8937 and a['checks_passed'] == a['checks_total'] == 35),
        ('raw_744_attempts_2232', len(raw) == v['raw_runs'] == 744 and len(attempts) == v['writer_attempts'] == 2232),
        ('raw_hash', v['raw_runs_sha256'] == sha(RAW) == '6737a23f81b9f35261156295e0404adf4f9e2df0f6d71af26ad2e32fb9f23ac8'),
        ('outcome_split', outcomes == Counter({'correct_admission': 1328, 'stale_occ_backpressure': 688, 'true_refusal': 216})),
        ('matrix_split', matrices == Counter({'concurrent_compatible': 584, 'concurrent_conflict': 104, 'ttl': 56})),
        ('concurrent_records_valid', all(r['outcome_ok'] and not r['infrastructure_error'] for r in raw if r['matrix'].startswith('concurrent'))),
        ('ttl_open_capture', len(ttl) == 56 and all(r['attempts'][1]['report']['write_finished_epoch'] < r['expires'] and r['attempts'][1]['report']['close_started_epoch'] >= r['expires'] and r['attempts'][2]['report']['open_epoch'] >= r['expires'] and r['final_sha256']['early'] == r['final_sha256']['pending'] != r['final_sha256']['late'] for r in ttl)),
        ('original_assets_frozen', all(sha(Path(m[key])) == m[f'{key}_sha256'] for m in v['candidate_builds'] for key in ('original_c', 'original_so', 'candidate_c', 'candidate_so'))),
        ('unpromoted_six', len(v['candidate_builds']) == 6 and all(m['build_returncode'] == 0 and not m['promoted'] and m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] for m in v['candidate_builds']) and v['promoted'] is False),
        ('timing_48_cells', len(cells) == 48 and all(cell['pairs'] == 6 and cell['sign_flip']['resamples'] == 10000 and cell['holm']['adjusted_p'] == 1.0 for cell in cells)),
        ('timing_unadjusted_signals_retained', sum(cell['mean_delta_95ci'][0] * cell['mean_delta_95ci'][1] > 0 for cell in cells) == 4 and not any(cell['sign_flip']['p_two_sided'] < .05 for cell in cells)),
        ('development_separate', (dev1['status'], dev1['raw_runs']) == ('failed', 14) and (dev2['checks_passed'], dev2['checks_total']) == (153, 153) and (dev3['checks_passed'], dev3['checks_total']) == (573, 573)),
        ('figure_sources', fig['raw_sha256'] == sha(RAW) and fig['script_sha256'] == sha(ROOT.parent / fig['script']) and len(fig['outputs']) == 5),
        ('paper_44_and_57_pages', paper['passed'] == paper['total'] == 44 and paper['pages'] == 57 and paper['real_agent_evidence'] is False),
        ('full_suite_239', 'Ran 239 tests in 151.250s' in full.read_text() and sha(full) == 'f7f608fd272dbf2818439df1f65b1c0c11f29c962c7887cd4b4393f071e2e55b'),
        ('real_agent_null', agent_null(v['real_agent']) and agent_null(a['real_agent'])),
    ]
    return {'schema': 'nonopen-concurrency-ttl-manifest-semantic-v1', 'version': '0.37',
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
                tier = 'development_or_failed_layout_preserved' if ('failed' in name or 'before_v37' in name) else 'mechanism_real_writer_and_isolated_candidate'
                f.write(json.dumps({'path': p.relative_to(ROOT).as_posix(), 'bytes': st.st_size,
                                    'sha256': sha(p), 'evidence_tier': tier}, sort_keys=True) + '\n')
    with AUD.open('w', encoding='utf-8') as f:
        json.dump(semantic(v, a), f, indent=2); f.write('\n')
    print(json.dumps({'members': sum(1 for _ in MAN.open()), 'manifest_sha256': sha(MAN),
                      'audit_sha256': sha(AUD), 'semantic': json.loads(AUD.read_text())['passed']}, indent=2))


if __name__ == '__main__':
    if not VAL.is_file() or not AUDIT.is_file():
        sys.exit('missing concurrent/TTL evidence')
    main()
