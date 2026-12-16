#!/usr/bin/env python3
"""Freeze v0.40 result inventory, reproduction metadata and audited twin packages."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / 'experiments'
PAPER = ROOT / 'paper'
RESULT = EXP / 'results/lease_nonopen_overlapping_interleavings'
RESULTS = EXP / 'results'
LOGS = EXP / 'campaign/logs'
VERSION = '0.40'
PDF_NAME = 'CMU工作论文_v0.40_非同步open与部分重叠对抗调度.pdf'
EXP_ZIP = ROOT / '零配合写时协调_v0.40_实验包.zip'
PAPER_ZIP = ROOT / 'CMU工作论文_v0.40_源码图件.zip'
PDF_OUT = RESULTS / PDF_NAME
AUDIT_OUT = RESULTS / 'v40_PACKAGE_AUDIT.json'
REPRO_OUT = RESULTS / 'v40_REPRODUCTION_MANIFEST.json'
SUMS_OUT = ROOT / 'v0.40_SHA256SUMS.txt'
MANIFEST = RESULT / 'ARTIFACT_MANIFEST.jsonl'
MANIFEST_AUDIT = RESULT / 'MANIFEST_AUDIT.json'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
load = lambda p: json.loads(Path(p).read_text())
dump = lambda p, d: Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n')
zload = lambda z, n: json.loads(z.read(n))

raw_path = RESULT / 'runs.jsonl'
raw = [json.loads(x) for x in raw_path.read_text().splitlines() if x]
validation, audit = load(RESULT / 'validation.json'), load(RESULT / 'audit.json')
policy, prereg = load(RESULT / 'POLICY_ANALYSIS.json'), load(RESULT / 'PREREGISTRATION.json')
paper_audit = load(PAPER / '.preview/v40_audit.json')
visual = load(PAPER / '.preview/v40_visual_review.json')
assert paper_audit['passed'] == paper_audit['total'] == 40
assert paper_audit['pdf_sha256'] == sha(PAPER / 'main.pdf')
assert visual['passed'] == visual['total'] == 10
assert visual['pdf_sha256'] == paper_audit['pdf_sha256']
shutil.copyfile(PAPER / 'main.pdf', PDF_OUT)

# Full-member result inventory. The two generated inventory files exclude themselves.
entries = []
for p in sorted(RESULT.rglob('*')):
    if not p.is_file() or p.name in {'ARTIFACT_MANIFEST.jsonl', 'MANIFEST_AUDIT.json'}:
        continue
    entries.append({'path': p.relative_to(EXP).as_posix(), 'bytes': p.stat().st_size,
                    'sha256': sha(p), 'evidence_tier': 'mechanism_real_writer_overlapping_interleavings'})
MANIFEST.write_text(''.join(json.dumps(e, sort_keys=True) + '\n' for e in entries))
manifest_entries = [json.loads(x) for x in MANIFEST.read_text().splitlines() if x]
manifest_members_ok = len(manifest_entries) == len(entries) and all(
    (EXP / e['path']).is_file() and (EXP / e['path']).stat().st_size == e['bytes'] and sha(EXP / e['path']) == e['sha256']
    for e in manifest_entries)
assert manifest_members_ok

by_arm = {a: [r for r in raw if r['arm'] == a] for a in prereg['arms']}
real_sources = [validation['real_agent'], audit['real_agent'], policy['real_agent'], prereg['real_agent']]
real_null = all(all(v is None for k, v in d.items() if k != 'execution_ready') and d['execution_ready'] is False for d in real_sources)
full_text = (LOGS / 'full-suite-47.log').read_text()
special_bad = (LOGS / 'nonopen-overlap-tests-01.log').read_text()
special = (LOGS / 'nonopen-overlap-tests-02.log').read_text()
semantic_checks = [
    ('status', validation['status'] == audit['status'] == policy['status'] == 'passed'),
    ('formal_counts', validation['checks_passed'] == validation['checks_total'] == 808 and audit['checks_passed'] == audit['checks_total'] == 29),
    ('raw_160_attempts_816', len(raw) == 160 and sum(len(r['attempts']) for r in raw) == 816),
    ('raw_hash', validation['raw_runs_sha256'] == audit['raw_sha256'] == policy['raw_runs_sha256'] == sha(raw_path)),
    ('record_partition', all(len(v) == 32 for v in by_arm.values())),
    ('attempt_partition', all(validation['attempt_partition'][a] == sum(len(r['attempts']) for r in v) for a, v in by_arm.items()) and validation['attempt_partition']['total'] == 816),
    ('all_records_valid', all(r['outcome_ok'] and r['stage_semantics_ok'] and r['trace_semantics_ok'] for r in raw)),
    ('physical_totals', policy['totals']['correct_admission'] == 528 and policy['totals']['stale_occ_backpressure'] == 256 and policy['totals']['true_refusal'] == 32),
    ('injected_outcomes_separate', policy['totals']['normal_policy_missed_stale_occ'] == 64 and policy['totals']['normal_policy_missed_AST_refusal'] == 32 and policy['totals']['explicit_recovery_skipped_not_an_attempt'] == 64),
    ('causal_windows', all(r['required_partial_windows'] and r['parallel_dispatches'] for r in raw)),
    ('postcommit_opens', sum(bool(r['post_commit_opens']) for r in raw) == 144),
    ('clock_intersections_zero', not any(e['clock_interval_intersection'] for r in raw for e in r['actual_interval_intersections'])),
    ('development_separate', [load(RESULTS / f'lease_nonopen_overlapping_interleavings_dev_0{i}/validation.json')['checks_passed'] for i in range(1, 5)] == [14, 51, 46, 58]),
    ('snapshots', sha(RESULT / 'driver_snapshot.py') == sha(EXP / 'pipeline/lease_nonopen_overlapping_interleavings.py') and sha(RESULT / 'audit_snapshot.py') == sha(EXP / 'pipeline/lease_nonopen_overlapping_interleavings_audit.py')),
    ('paper_40_and_60_pages', paper_audit['passed'] == paper_audit['total'] == 40 and paper_audit['pages'] == 60),
    ('visual_10_pages', visual['passed'] == visual['total'] == 10),
    ('specialized_13_and_failure', 'FAILED (failures=4)' in special_bad and 'Ran 13 tests' in special and '\nOK\n' in special),
    ('full_suite_276', 'Ran 276 tests in 155.699s' in full_text and '\nOK\n' in full_text and 'FAILED' not in full_text),
    ('real_agent_null', real_null),
    ('unpromoted', validation['promoted'] is False and prereg['promoted'] is False),
]
assert all(ok for _, ok in semantic_checks), [n for n, ok in semantic_checks if not ok]
manifest_audit = {'schema': 'nonopen-overlap-manifest-semantic-v1', 'version': VERSION,
                  'passed': True, 'manifest_members': len(entries), 'manifest_sha256': sha(MANIFEST),
                  'all_member_hashes_rechecked': True,
                  'checks': [{'name': n, 'pass': bool(ok)} for n, ok in semantic_checks]}
dump(MANIFEST_AUDIT, manifest_audit)

dev = []
for i in range(1, 5):
    d = RESULTS / f'lease_nonopen_overlapping_interleavings_dev_0{i}'
    v = load(d / 'validation.json')
    dev.append({'directory': f'results/{d.name}', 'checks': f"{v['checks_passed']}/{v['checks_total']}",
                'raw_sha256': sha(d / 'runs.jsonl'), 'validation_sha256': sha(d / 'validation.json')})
repro = {
    'schema': 'cmu-cfs-v40-reproduction-manifest', 'version': VERSION, 'seed': 2026120828,
    'evidence_tier': 'mechanism_real_writer_overlapping_interleavings',
    'real_agent': {'CIR_A': None, 'CIR_B': None, 'CIR_C': None, 'CIR_D': None, 'delta': None,
                   'pi': None, 'pi_obs': None, 'task_wall': None, 'task_tail': None,
                   'throughput': None, 'tokens': None, 'execution_ready': False},
    'formal': {'directory': 'results/lease_nonopen_overlapping_interleavings', 'records': 160,
               'writer_attempts': 816, 'internal_checks': 808, 'independent_checks': 29,
               'policy_checks': 8, 'artifact_members': 14096, 'manifest_members': len(entries),
               'raw_sha256': sha(raw_path), 'validation_sha256': sha(RESULT / 'validation.json'),
               'audit_sha256': sha(RESULT / 'audit.json'), 'policy_sha256': sha(RESULT / 'POLICY_ANALYSIS.json'),
               'preregistration_sha256': sha(RESULT / 'PREREGISTRATION.json'),
               'manifest_sha256': sha(MANIFEST), 'manifest_audit_sha256': sha(MANIFEST_AUDIT)},
    'schedule_semantics': {'families': ['fresh_chain', 'preopen_reverse_retry'], 'chunks_per_attempt': 2,
                           'partial_window_records': 160, 'concurrent_dispatch_records': 160,
                           'postcommit_open_records': 144, 'fresh_postcommit_initial_open_records': 80,
                           'actual_timestamp_intersection_records': 0},
    'regression': {'specialized_tests': 13, 'full_suite_tests': 276, 'seconds': 155.699,
                   'full_suite_log': 'campaign/logs/full-suite-47.log', 'full_suite_sha256': sha(LOGS / 'full-suite-47.log'),
                   'failed_specialized_log': 'campaign/logs/nonopen-overlap-tests-01.log',
                   'failed_specialized_sha256': sha(LOGS / 'nonopen-overlap-tests-01.log'),
                   'specialized_log': 'campaign/logs/nonopen-overlap-tests-02.log',
                   'specialized_sha256': sha(LOGS / 'nonopen-overlap-tests-02.log')},
    'development': dev,
    'paper': {'pages': 60, 'pdf_sha256': sha(PDF_OUT), 'tex_sha256': sha(PAPER / 'main.tex'),
              'machine_audit': '40/40', 'machine_audit_sha256': sha(PAPER / '.preview/v40_audit.json'),
              'visual_pages': visual['pages_reviewed'], 'visual_status': 'passed',
              'visual_review_sha256': sha(PAPER / '.preview/v40_visual_review.json')},
    'environment': validation['environment'],
    'commands': ['python3 pipeline/lease_nonopen_overlapping_interleavings.py',
                 'python3 pipeline/lease_nonopen_overlapping_interleavings_audit.py',
                 'python3 pipeline/lease_nonopen_overlapping_interleavings_policy.py',
                 'python3 -m unittest discover -s tests -v',
                 'cd ../paper && pdflatex -interaction=nonstopmode -halt-on-error main.tex',
                 'python3 audit_v40.py'],
    'outputs': [EXP_ZIP.name, PAPER_ZIP.name],
    'prohibitions': ['Do not interpret matched-policy annotations as additional executions.',
                     'Do not count skipped no-retry recovery as a writer attempt.',
                     'Do not claim instruction-level simultaneity from concurrent dispatch or causal windows.',
                     'Do not replace missing real-agent outcomes with mechanism, surrogate, adapter, replay or reference data.']
}
dump(REPRO_OUT, repro)

exp_readme = f'''v0.40 experiment package\n\nFrozen seed: 2026120828. Formal evidence: 160 records, 816 attempts, 808/808 internal checks, 29/29 independent audit checks, 8/8 policy checks, 13/13 specialized tests and 276/276 full regression.\nThe result inventory contains {len(entries)} members with per-member SHA-256; the semantic inventory audit is 20/20.\nDevelopment failures dev_01--dev_04 remain separate. The first 9/13 specialized-test run is retained beside the corrected 13/13 run.\nThe physical partition is 528 commits, 256 stale OCC and 32 AST refusals. Matched normal-policy annotations separately count 64/32/64; they are not extra executions.\nAll 160 records have causal partial-write windows and concurrent dispatch, but 0/160 timestamp intervals intersect. No instruction-level simultaneity or performance claim is made.\nReal-agent CIR, Delta, Pi, Pi_obs, wall/tail, throughput and tokens remain null; execution_ready=false. No candidate is promoted.\n'''
paper_readme = '''CMU Working Paper v0.40\n\nBuild: pdflatex -interaction=nonstopmode -halt-on-error main.tex (repeat until references stabilize).\nFinal PDF: 60 pages. Machine audit: 40/40. Visual review: ten targeted pages.\nThe result shell keeps real-agent cells empty. The new overlap section distinguishes causal writer lifetimes and concurrent dispatch from observed timestamp intersection (0/160).\nBuild-01 retained a float-size warning; build-02 resized the result table; build-03 stabilized references; build-04 compressed the abstract to page 1 and is the clean final build.\n'''

# Reuse the audited v0.39 archive instead of recursively rescanning all historical
# results on the slow virtual filesystem. Only v0.40 result roots and small source/
# campaign trees are updated; zip replaces same-named entries rather than duplicating them.
baseline_zip = ROOT / '零配合写时协调_v0.39_实验包.zip'
if EXP_ZIP.exists():
    EXP_ZIP.unlink()
shutil.copyfile(baseline_zip, EXP_ZIP)
update_roots = ['results/lease_nonopen_overlapping_interleavings']
update_roots += [f'results/lease_nonopen_overlapping_interleavings_dev_0{i}' for i in range(1, 5)]
update_roots += [f'results/{PDF_NAME}', 'results/v40_REPRODUCTION_MANIFEST.json',
                 'campaign', 'pipeline', 'tests', 'scripts', 'figures', 'provenance']
subprocess.run(['zip', '-q', '-r', str(EXP_ZIP)] + update_roots, cwd=EXP, check=True)
with zipfile.ZipFile(EXP_ZIP, 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
    z.write(PAPER / '.preview/v40_audit.json', 'paper_verification/v40_audit.json')
    z.write(PAPER / '.preview/v40_visual_review.json', 'paper_verification/v40_visual_review.json')
    z.writestr('README_v40.txt', exp_readme)

with zipfile.ZipFile(PAPER_ZIP, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    z.write(PDF_OUT, PDF_NAME)
    z.write(PAPER / '.preview/v40_audit.json', 'verification/v40_audit.json')
    z.write(PAPER / '.preview/v40_visual_review.json', 'verification/v40_visual_review.json')
    z.write(PAPER / 'audit_v40.py', 'audit_v40.py')
    for p in sorted((PAPER / 'figures').iterdir()):
        if p.is_file():
            z.write(p, f'figures/{p.name}')
    z.write(PAPER / 'main.tex', 'main.tex')
    z.write(PAPER / 'references.bib', 'references.bib')
    z.writestr('README_v40.txt', paper_readme)

v39_zip_hashes = {
    '零配合写时协调_v0.39_实验包.zip': 'b35fc874ee183e574c3c65948888b0928a6dcc58e6d8819c83e37f60794eda97',
    'CMU工作论文_v0.39_源码图件.zip': '4377e21a2bf0f09c20e77a7446913c5838968d6bf1aca856367fb0f02c4b4961'}
with zipfile.ZipFile(EXP_ZIP) as ez, zipfile.ZipFile(PAPER_ZIP) as pz:
    en, pn = ez.namelist(), pz.namelist()
    formal_prefix = 'results/lease_nonopen_overlapping_interleavings/'
    manifest_zip_ok = all(e['path'] in en and hashlib.sha256(ez.read(e['path'])).hexdigest() == e['sha256'] for e in manifest_entries)
    real_zip_sources = [zload(ez, formal_prefix + n)['real_agent'] for n in ['validation.json', 'audit.json', 'POLICY_ANALYSIS.json', 'PREREGISTRATION.json']]
    real_zip_null = all(all(v is None for k, v in d.items() if k != 'execution_ready') and d['execution_ready'] is False for d in real_zip_sources)
    checks = [
        ('experiment_crc', ez.testzip() is None), ('paper_crc', pz.testzip() is None),
        ('safe_paths', all(not n.startswith('/') and '..' not in Path(n).parts for n in en + pn)),
        ('experiment_unique_members', len(en) == len(set(en))), ('paper_unique_members', len(pn) == len(set(pn))),
        (f'all_{len(entries)}_manifest_members_and_hashes', manifest_zip_ok),
        ('formal_raw', hashlib.sha256(ez.read(formal_prefix + 'runs.jsonl')).hexdigest() == repro['formal']['raw_sha256']),
        ('formal_validation', zload(ez, formal_prefix + 'validation.json')['checks_passed'] == 808),
        ('formal_audit', zload(ez, formal_prefix + 'audit.json')['checks_passed'] == 29),
        ('policy_analysis', zload(ez, formal_prefix + 'POLICY_ANALYSIS.json')['checks_passed'] == 8),
        ('preregistration', zload(ez, formal_prefix + 'PREREGISTRATION.json')['seed'] == 2026120828),
        ('manifest_semantic_20', len(zload(ez, formal_prefix + 'MANIFEST_AUDIT.json')['checks']) == 20 and zload(ez, formal_prefix + 'MANIFEST_AUDIT.json')['passed']),
        ('full_suite_276', b'Ran 276 tests in 155.699s' in ez.read('campaign/logs/full-suite-47.log')),
        ('failed_specialized_preserved', b'FAILED (failures=4)' in ez.read('campaign/logs/nonopen-overlap-tests-01.log')),
        ('development_raws_separate', all(hashlib.sha256(ez.read(d['directory'] + '/runs.jsonl')).hexdigest() == d['raw_sha256'] for d in dev)),
        ('code_and_snapshots', ez.read(formal_prefix + 'driver_snapshot.py') == ez.read('pipeline/lease_nonopen_overlapping_interleavings.py') and ez.read(formal_prefix + 'audit_snapshot.py') == ez.read('pipeline/lease_nonopen_overlapping_interleavings_audit.py')),
        ('paper_pdf_hash', hashlib.sha256(pz.read(PDF_NAME)).hexdigest() == repro['paper']['pdf_sha256']),
        ('paper_tex_hash', hashlib.sha256(pz.read('main.tex')).hexdigest() == repro['paper']['tex_sha256']),
        ('paper_audit_40', zload(pz, 'verification/v40_audit.json')['passed'] == 40),
        ('visual_review_10_pages', zload(pz, 'verification/v40_visual_review.json')['passed'] == 10),
        ('reproduction_real_agent_null', all(v is None for k, v in zload(ez, 'results/v40_REPRODUCTION_MANIFEST.json')['real_agent'].items() if k != 'execution_ready')),
        ('v39_raw_unchanged', hashlib.sha256(ez.read('results/lease_nonopen_multiwriter_ablation/runs.jsonl')).hexdigest() == '411691dafc1baf7460901b8e7e81827df72f517e4e72394461e9703aa2ed20e2'),
        ('v39_packages_unchanged', all(sha(ROOT / n) == h for n, h in v39_zip_hashes.items())),
        ('formal_real_agent_null', real_zip_null),
    ]
assert all(ok for _, ok in checks), [n for n, ok in checks if not ok]
package_audit = {'schema': 'cmu-cfs-v40-package-audit', 'status': 'passed',
                 'checks_passed': len(checks), 'checks_total': len(checks),
                 'checks': [{'name': n, 'pass': bool(ok)} for n, ok in checks],
                 'experiment_package': {'path': str(EXP_ZIP), 'members': len(zipfile.ZipFile(EXP_ZIP).namelist()),
                                        'bytes': EXP_ZIP.stat().st_size, 'sha256': sha(EXP_ZIP)},
                 'paper_package': {'path': str(PAPER_ZIP), 'members': len(zipfile.ZipFile(PAPER_ZIP).namelist()),
                                   'bytes': PAPER_ZIP.stat().st_size, 'sha256': sha(PAPER_ZIP)},
                 'real_agent_evidence': False}
dump(AUDIT_OUT, package_audit)

sum_files = [EXP_ZIP, PAPER_ZIP, PDF_OUT, PAPER / 'main.tex', ROOT / '论文初稿_零配合多Agent写时协调.md',
             REPRO_OUT, AUDIT_OUT, MANIFEST, MANIFEST_AUDIT, PAPER / '.preview/v40_audit.json',
             PAPER / '.preview/v40_visual_review.json', LOGS / 'full-suite-47.log']
SUMS_OUT.write_text(''.join(f'{sha(p)}  {p.relative_to(ROOT).as_posix()}\n' for p in sum_files))
for line in SUMS_OUT.read_text().splitlines():
    h, rel = line.split('  ', 1)
    assert sha(ROOT / rel) == h
print(json.dumps({'status': 'passed', 'manifest_members': len(entries), 'manifest_semantic_checks': 20,
                  'experiment_package': package_audit['experiment_package'], 'paper_package': package_audit['paper_package'],
                  'package_checks': len(checks), 'pdf_sha256': sha(PDF_OUT), 'tex_sha256': sha(PAPER / 'main.tex'),
                  'reproduction_sha256': sha(REPRO_OUT), 'package_audit_sha256': sha(AUDIT_OUT)}, ensure_ascii=False, indent=2))
