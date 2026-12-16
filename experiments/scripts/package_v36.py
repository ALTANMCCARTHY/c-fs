#!/usr/bin/env python3
"""Freeze and independently audit the v0.36 paper, source and experiment bundles."""
import hashlib, json, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / 'experiments'; PAPER = ROOT / 'paper'
FORMAL = EXP / 'results/lease_crossowner_rowcount_nonopen'
VERSION = '0.36'; V = '36'
SOURCE_ZIP = ROOT / f'CMU工作论文_v{VERSION}_源码图件.zip'
EXP_ZIP = ROOT / f'零配合写时协调_v{VERSION}_实验包.zip'
PDF_OUT = ROOT / f'CMU工作论文_零配合多Agent写时协调_v{VERSION}.pdf'
REPRO = EXP / f'results/v{V}_REPRODUCTION_MANIFEST.json'
AUDIT_OUT = EXP / f'results/v{V}_PACKAGE_AUDIT.json'
SUMS = ROOT / f'v{VERSION}_SHA256SUMS.txt'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rel(p): return Path(p).resolve().relative_to(ROOT).as_posix()
def tree(d): return sorted(p for p in Path(d).rglob('*') if p.is_file() and not p.is_symlink())
agent_null = lambda d: all(value is None for key, value in d.items() if key != 'execution_ready') and d.get('execution_ready') is False

v = json.loads((FORMAL / 'validation.json').read_text())
a = json.loads((FORMAL / 'audit.json').read_text())
original = [Path(x['path']) for x in v['metadata']['asset_hashes'].values()]
original += [Path(v['metadata'][k]) for k in ['moa1_c', 'moa1_so', 'symbol_diff']]
source_paths = [PAPER / 'main.tex', PAPER / 'main.bbl', PAPER / 'main.pdf',
                PAPER / 'make_fig23_nonopen.py', PAPER / 'audit_v36.py',
                PAPER / '.preview/v36_audit.json', PAPER / '.preview/v36_visual_review.json',
                ROOT / '论文初稿_零配合多Agent写时协调.md', EXP / 'results/MILESTONE_v36.md',
                PAPER / '.preview/main_v35_before_v36.pdf', PAPER / '.preview/main_v35_before_v36.tex',
                EXP / 'results/v36_PACKAGE_AUDIT_failed_01.json', ROOT / 'v0.36_SHA256SUMS_failed_01.txt']
source_paths += [PAPER / f'figures/fig23_nonopen_alias.{x}' for x in ['png', 'svg', 'data.json', 'alt.txt', 'export.json']]
source_paths += [PAPER / '.preview' / x for x in [
    'fig23_nonopen_v01.png', 'fig23_nonopen_v01.svg', 'fig23_nonopen_export_v01.json',
    'fig23_nonopen_alt_v01.txt', 'fig23_nonopen_v02.png', 'fig23_nonopen_export_v02.json']]
source_paths += [PAPER / f'.preview/v36_final_p{n:02d}.png' for n in [1, 2, 16, 18, 19, 48, 49, 50, 51, 52]]
source_paths += [PAPER / f'.preview/v36_build02_p{n:02d}.png' for n in [1, 2, 16, 17, 18, 19]]
code_paths = [EXP / 'pipeline/lease_crossowner_rowcount_nonopen.py',
              EXP / 'pipeline/lease_crossowner_rowcount_nonopen_audit.py',
              EXP / 'tests/test_lease_crossowner_rowcount_nonopen.py',
              EXP / 'pipeline/lease_crossowner_rowcount.py', EXP / 'pipeline/lease_crossowner_rowcount_audit.py',
              EXP / 'tests/test_lease_crossowner_rowcount.py',
              EXP / 'pipeline/lease_crossowner_propagation.py', EXP / 'pipeline/lease_crossowner_propagation_audit.py',
              EXP / 'tests/test_lease_crossowner_propagation.py',
              EXP / 'pipeline/lease_crossowner_overflow.py', EXP / 'pipeline/lease_crossowner_overflow_audit.py',
              EXP / 'tests/test_lease_crossowner_overflow.py',
              PAPER / 'make_fig20_crossowner.py', PAPER / 'make_fig21_propagation.py', PAPER / 'make_fig22_rowcount.py']
source_paths += code_paths
source_paths += [EXP / 'scripts/build_lease_manifest_v36.py', EXP / 'scripts/audit_lease_manifest_v36.py', EXP / 'scripts/package_v36.py']
source_paths += [p for p in original if p.suffix in {'.c', '.py', '.sh'}]
source_paths = sorted(set(source_paths), key=rel)
log_names = [
    'nonopen-layout-precheck.log', 'nonopen-probe-01.log', 'nonopen-dev-01.log',
    'nonopen-dev-audit-01.log', 'nonopen-formal-01.log', 'nonopen-audit-01.log',
    'nonopen-stats-summary.log', 'nonopen-tests-01.log', 'full-suite-41.log',
    'fig23-nonopen-01.log', 'fig23-nonopen-02.log', 'fig23-nonopen-03.log',
    'fig23-image-metadata-01.log', 'fig23-image-metadata-02.log', 'fig23-image-metadata-03.log',
    'fig23-palette-audit.log', 'paper-v36-build-01.log', 'paper-v36-build-02.log',
    'paper-v36-build-03.log', 'paper-v36-audit-01.log', 'paper-v36-audit-failed-01.log',
    'paper-v36-audit-02.log', 'lease-manifest-v36-build.log', 'lease-manifest-v36-audit.log',
    'package-v36-01.log']
logs = [EXP / 'campaign/logs' / n for n in log_names]
aux = [ROOT / '论文初稿_零配合多Agent写时协调.md', EXP / 'results/MILESTONE_v36.md',
       EXP / 'campaign/queue.json', EXP / 'campaign/heartbeat.json', EXP / 'campaign/recovery.json',
       EXP / 'campaign/research_log.md', EXP / 'campaign/daily/2026-12-08.md']
repro_paths = tree(FORMAL) + tree(EXP / 'results/lease_crossowner_rowcount_nonopen_dev_01')
repro_paths += tree(EXP / 'results/lease_crossowner_rowcount_nonopen_probe_01')
repro_paths += original + code_paths + logs + aux + source_paths
repro_paths += [EXP / 'scripts/build_lease_manifest_v36.py', EXP / 'scripts/audit_lease_manifest_v36.py', EXP / 'scripts/package_v36.py']
repro_paths = sorted(set(repro_paths), key=rel)
missing = [str(p) for p in source_paths + repro_paths if not p.is_file()]
if missing:
    raise SystemExit('missing files: ' + repr(missing))


def entry(p):
    path = rel(p); tier = 'mechanism_real_writer_and_isolated_candidate'
    if 'dev_01' in path or 'probe_01' in path or 'failed' in path:
        tier = 'development_probe_or_failed_mechanism_not_formal'
    if 'real_agent' in path:
        tier = 'real_agent_empty'
    return {'path': path, 'bytes': p.stat().st_size, 'sha256': sha(p), 'evidence_tier': tier}


repro = {'schema': 'cmu-zero-coordination-reproduction-v1', 'version': VERSION,
         'generated_at': '2026-12-08T08:39:53+08:00',
         'formal_result': 'experiments/results/lease_crossowner_rowcount_nonopen/validation.json',
         'entries': [entry(p) for p in repro_paths],
         'packages': {'source': SOURCE_ZIP.name, 'experiments': EXP_ZIP.name},
         'real_agent': {'cir': None, 'delta': None, 'pi': None, 'pi_obs': None,
                        'wall': None, 'tail': None, 'throughput': None, 'tokens': None,
                        'execution_ready': False}}
REPRO.write_text(json.dumps(repro, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def make_zip(path, paths, rootname):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in paths:
            z.write(p, rootname + '/' + rel(p))


make_zip(SOURCE_ZIP, source_paths, f'CMU工作论文_v{VERSION}_源码图件')
make_zip(EXP_ZIP, repro_paths + [REPRO], f'零配合写时协调_v{VERSION}_实验包')
PDF_OUT.write_bytes((PAPER / 'main.pdf').read_bytes())

with zipfile.ZipFile(SOURCE_ZIP) as zs, zipfile.ZipFile(EXP_ZIP) as ze:
    snames = set(zs.namelist()); enames = set(ze.namelist())
    crc_source = zs.testzip(); crc_exp = ze.testzip()
    sp = lambda p: f'CMU工作论文_v{VERSION}_源码图件/{p}'
    ep = lambda p: f'零配合写时协调_v{VERSION}_实验包/{p}'
    sm = lambda p: json.loads(zs.read(sp(p)))
    em = lambda p: json.loads(ze.read(ep(p)))
    machine = sm('paper/.preview/v36_audit.json'); visual = sm('paper/.preview/v36_visual_review.json')
    queue = em('experiments/campaign/queue.json'); heart = em('experiments/campaign/heartbeat.json')
    recovery = em('experiments/campaign/recovery.json')
    val = em('experiments/results/lease_crossowner_rowcount_nonopen/validation.json')
    aud = em('experiments/results/lease_crossowner_rowcount_nonopen/audit.json')
    dev = em('experiments/results/lease_crossowner_rowcount_nonopen_dev_01/validation.json')
    probes = em('experiments/results/lease_crossowner_rowcount_nonopen_probe_01/probe.json')
    manifest = em('experiments/results/v36_REPRODUCTION_MANIFEST.json')
    entries_ok = all(sha(ROOT / e['path']) == e['sha256'] and (ROOT / e['path']).stat().st_size == e['bytes'] for e in manifest['entries'])
    log = (EXP / 'campaign/logs/lease-manifest-v36-audit.log').read_text()
    chinese = zs.read(sp('论文初稿_零配合多Agent写时协调.md')).decode('utf-8')
    cells = [cell for variant in val['performance']['variants'].values() for operations in variant.values() for cell in operations.values()]
    raw = [json.loads(line) for line in ze.read(ep('experiments/results/lease_crossowner_rowcount_nonopen/runs.jsonl')).decode().splitlines() if line]
    core = [r for r in raw if r['matrix'] == 'core']
    hardlinks = [r for r in core if r['operation'] == 'hardlink']
    symlinks = [r for r in core if r['operation'] == 'symlink']
    checks = [
        ('source_crc', crc_source is None), ('experiment_crc', crc_exp is None),
        ('source_pdf', hashlib.sha256(zs.read(sp('paper/main.pdf'))).hexdigest() == sha(PAPER / 'main.pdf') == '3480556d922a614df3c5b3f48988772ba492487681ac03b5d7b9c9dc42ce0b43'),
        ('versioned_pdf', sha(PDF_OUT) == sha(PAPER / 'main.pdf')),
        ('source_tex', hashlib.sha256(zs.read(sp('paper/main.tex'))).hexdigest() == '9edc0d531a3751abfd84a45e8c2d6e4296674411fb4521bcead5f6cf754e03ff'),
        ('paper_machine_45', machine['passed'] == machine['total'] == 45 and machine['pages'] == 54),
        ('paper_visual_10', visual['status'] == 'passed' and len(visual['pages']) == 10 and all(x['page'] and x['observation'] for x in visual['pages'])),
        ('figure_five_members', all(sp(f'paper/figures/fig23_nonopen_alias.{x}') in snames for x in ['png', 'svg', 'data.json', 'alt.txt', 'export.json'])),
        ('failed_figure_and_audits_retained', all(sp(f'paper/.preview/{x}') in snames for x in ['fig23_nonopen_v01.png', 'fig23_nonopen_v01.svg', 'fig23_nonopen_export_v01.json', 'fig23_nonopen_alt_v01.txt', 'fig23_nonopen_v02.png', 'fig23_nonopen_export_v02.json']) and sp('experiments/results/v36_PACKAGE_AUDIT_failed_01.json') in snames and sm('experiments/results/v36_PACKAGE_AUDIT_failed_01.json')['checks_passed'] == 24 and 'AttributeError' in (EXP / 'campaign/logs/paper-v36-audit-failed-01.log').read_text() and "list' object has no attribute 'get'" in (EXP / 'campaign/logs/paper-v36-audit-failed-01.log').read_text()),
        ('formal_counts', val['checks_passed'] == val['checks_total'] == 5051 and aud['checks_passed'] == aud['checks_total'] == 42),
        ('formal_hashes', hashlib.sha256(ze.read(ep('experiments/results/lease_crossowner_rowcount_nonopen/validation.json'))).hexdigest() == 'df39ec5c6097bccb6d9460f887a661ef7da99313db18e835f8c4102306e4b861' and hashlib.sha256(ze.read(ep('experiments/results/lease_crossowner_rowcount_nonopen/audit.json'))).hexdigest() == '50fa134a94ec745ffb3205f662b62446893c615ff26289507834d6538b48e8d3'),
        ('raw_1452', len(raw) == 1452 and val['raw_runs'] == 1452 and val['raw_runs_sha256'] == '794cdb8692836eb9202246236ad5ed4610eb97fb629827c90a6b5f4e9186dd16'),
        ('core_split', val['core_outcomes'] == {'correct_admission': 245, 'true_refusal': 105, 'overflow_refusal': 140, 'path_refusal': 70, 'documented_hardlink_bypass': 28, 'rows': 588, 'infrastructure_errors': 0}),
        ('alias_evidence', len(hardlinks) == 28 and len(symlinks) == 112 and all(r['outcome'] == 'documented_hardlink_bypass' and r['alias_same_inode'] and r['alias_link_count'] >= 2 and r['alias_sha256'] == r['payload_sha256'] == r['final_sha256'] and not r['ast_invoked'] and not r['server_ast_invoked'] for r in hardlinks) and all(r['outcome_correct'] and r['alias_evidence_ok'] for r in symlinks)),
        ('timing_signals', len(cells) == 72 and all(cell['pairs'] == 6 and cell['holm']['adjusted_p'] == 1.0 for cell in cells) and sum(cell['mean_delta_95ci'][0] > 0 or cell['mean_delta_95ci'][1] < 0 for cell in cells) == 8 and sum(cell['sign_flip']['p_two_sided'] < 0.05 for cell in cells) == 6),
        ('manifest_16865', len([x for x in ze.read(ep('experiments/results/lease_crossowner_rowcount_nonopen/ARTIFACT_MANIFEST.jsonl')).decode().splitlines() if x]) == 16865),
        ('member_semantic', em('experiments/results/lease_crossowner_rowcount_nonopen/MANIFEST_AUDIT.json')['passed']),
        ('member_independent_20', '"checks_passed": 20' in log and '"checks_total": 20' in log),
        ('repro_entries', entries_ok and len(manifest['entries']) == len(repro_paths)),
        ('development_and_probe_dirs', dev['raw_runs'] == 119 and dev['checks_passed'] == dev['checks_total'] == 678 and isinstance(probes, list) and len(probes) == 6 and all(r['outcome_correct'] and not r['infrastructure_error'] for r in probes)),
        ('queue_53_0_1', queue['counts'] == {'completed': 53, 'in_progress': 0, 'pending': 1} and next(x for x in queue['tasks'] if x['id'] == 'crossowner-rowcount-nonopen-robustness')['status'] == 'completed' and next(x for x in queue['tasks'] if x['id'] == 'crossowner-nonopen-concurrency-ttl-robustness')['status'] == 'pending'),
        ('recovery_v36', heart['last_complete_id'] == 'crossowner-rowcount-nonopen-robustness' and recovery['paper_pages'] == 54 and recovery['last_completed'] == 'crossowner-rowcount-nonopen-robustness'),
        ('chinese_v36_appendix', '54 页、22 个正文图' in chinese and 'full-suite-41.log' in chinese and 'v0.7–v0.36' in chinese and '5051/5051' in chinese and '16,865' in chinese),
        ('unpromoted', len(val['metadata']['candidate_builds']) == 6 and all(not m['promoted'] and m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] for m in val['metadata']['candidate_builds']) and val['promoted'] is False),
        ('real_agent_null', agent_null(val['real_agent_results']) and agent_null(aud['real_agent_results']) and not manifest['real_agent']['execution_ready'] and all(value is None for key, value in manifest['real_agent'].items() if key != 'execution_ready')),
    ]
report = {'schema': 'cmu-package-audit-v1', 'version': VERSION,
          'status': 'passed' if all(x for _, x in checks) else 'failed',
          'source_members': len(snames), 'experiment_members': len(enames),
          'source_zip_sha256': sha(SOURCE_ZIP), 'experiment_zip_sha256': sha(EXP_ZIP),
          'checks_passed': sum(x for _, x in checks), 'checks_total': len(checks),
          'checks': [{'name': n, 'pass': ok} for n, ok in checks], 'real_agent_execution': False}
AUDIT_OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
sum_paths = [SOURCE_ZIP, EXP_ZIP, PDF_OUT, PAPER / 'main.pdf', PAPER / 'main.tex',
             ROOT / '论文初稿_零配合多Agent写时协调.md', REPRO, AUDIT_OUT, EXP / 'results/MILESTONE_v36.md',
             FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl',
             FORMAL / 'PREREGISTRATION.json', FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json',
             PAPER / '.preview/v36_audit.json', PAPER / '.preview/v36_visual_review.json',
             EXP / 'campaign/logs/full-suite-41.log', EXP / 'campaign/logs/lease-manifest-v36-build.log',
             EXP / 'campaign/logs/lease-manifest-v36-audit.log', PAPER / 'figures/fig23_nonopen_alias.png',
             PAPER / 'figures/fig23_nonopen_alias.data.json', PAPER / 'figures/fig23_nonopen_alias.export.json',
             PAPER / 'make_fig23_nonopen.py', EXP / 'results/v36_PACKAGE_AUDIT_failed_01.json',
             ROOT / 'v0.36_SHA256SUMS_failed_01.txt', EXP / 'campaign/logs/package-v36-01.log']
SUMS.write_text('\n'.join(f'{sha(p)}  {rel(p)}' for p in sum_paths) + '\n', encoding='utf-8')
print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                  'source_members': len(snames), 'experiment_members': len(enames),
                  'source_zip': str(SOURCE_ZIP), 'source_sha256': sha(SOURCE_ZIP),
                  'experiment_zip': str(EXP_ZIP), 'experiment_sha256': sha(EXP_ZIP),
                  'reproduction_entries': len(repro_paths), 'package_audit': str(AUDIT_OUT),
                  'sha256sums': str(SUMS)}, ensure_ascii=False, indent=2))
raise SystemExit(0 if report['status'] == 'passed' else 1)
