#!/usr/bin/env python3
"""Freeze and independently audit the v0.35 paper, source and experiment bundles."""
import hashlib,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
EXP=ROOT/'experiments'; PAPER=ROOT/'paper'; FORMAL=EXP/'results/lease_crossowner_rowcount'
VERSION='0.35'; V='35'
SOURCE_ZIP=ROOT/f'CMU工作论文_v{VERSION}_源码图件.zip'
EXP_ZIP=ROOT/f'零配合写时协调_v{VERSION}_实验包.zip'
PDF_OUT=ROOT/f'CMU工作论文_零配合多Agent写时协调_v{VERSION}.pdf'
REPRO=EXP/f'results/v{V}_REPRODUCTION_MANIFEST.json'
AUDIT_OUT=EXP/f'results/v{V}_PACKAGE_AUDIT.json'
SUMS=ROOT/f'v{VERSION}_SHA256SUMS.txt'
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rel(p):return Path(p).resolve().relative_to(ROOT).as_posix()
def tree(d):return sorted(p for p in Path(d).rglob('*') if p.is_file() and not p.is_symlink())
agent_null=lambda d:all(value is None for key,value in d.items() if key!='execution_ready') and d.get('execution_ready') is False

v=json.loads((FORMAL/'validation.json').read_text())
a=json.loads((FORMAL/'audit.json').read_text())
original=[Path(x['path']) for x in v['metadata']['asset_hashes'].values()]
original += [Path(v['metadata'][k]) for k in ['moa1_c','moa1_so','symbol_diff']]
source_paths=[PAPER/'main.tex',PAPER/'main.bbl',PAPER/'main.pdf',PAPER/'make_fig22_rowcount.py',PAPER/'audit_v35.py',PAPER/'.preview/v35_audit.json',PAPER/'.preview/v35_visual_review.json',PAPER/'.preview/v35_audit_failed_01.json']
source_paths += [PAPER/f'figures/fig22_rowcount_overflow.{x}' for x in ['png','svg','data.json','alt.txt','export.json']]
source_paths += [PAPER/f'.preview/{x}' for x in ['fig22_rgba_v01.png','fig22_export_v01.json','fig22_alt_v01.txt']]
source_paths += [PAPER/f'.preview/v35_final_p{n:02d}.png' for n in [1,14,15,16,17,45,46,47,48,49,50]]
code_paths=[EXP/'pipeline/lease_crossowner_rowcount.py',EXP/'pipeline/lease_crossowner_rowcount_audit.py',EXP/'tests/test_lease_crossowner_rowcount.py',EXP/'pipeline/lease_crossowner_propagation.py',EXP/'pipeline/lease_crossowner_propagation_audit.py',EXP/'tests/test_lease_crossowner_propagation.py',EXP/'pipeline/lease_crossowner_overflow.py',EXP/'pipeline/lease_crossowner_overflow_audit.py',EXP/'tests/test_lease_crossowner_overflow.py',PAPER/'make_fig20_crossowner.py',PAPER/'make_fig21_propagation.py']
source_paths += code_paths
source_paths += [EXP/'scripts/build_lease_manifest_v35.py',EXP/'scripts/audit_lease_manifest_v35.py',EXP/'scripts/package_v35.py']
source_paths += [p for p in original if p.suffix in {'.c','.py','.sh'}]
source_paths=sorted(set(source_paths),key=rel)
log_names=['rowcount-layout-precheck.log','rowcount-dev-01.log','rowcount-dev-01-rerun.log','rowcount-dev-01-rerun-02.log','rowcount-dev-audit-01.log','rowcount-dev-audit-02.log','rowcount-formal-01.log','rowcount-audit-01.log','rowcount-audit-02.log','rowcount-tests-01.log','rowcount-stats-summary.log','full-suite-40.log','fig22-palette-audit.log','fig22-rowcount-01.log','fig22-rowcount-02.log','fig22-image-metadata-rgba-v01.log','fig22-image-metadata-02.log','paper-v35-build-01.log','paper-v35-build-02.log','paper-v35-build-03.log','paper-v35-audit-01.log','paper-v35-audit-02.log','paper-v35-visual-render.log','lease-manifest-v35-build.log','lease-manifest-v35-audit.log']
logs=[EXP/'campaign/logs'/n for n in log_names]
logs += [EXP/'campaign/logs/rowcount-driver-failed-01.py']
aux=[ROOT/'论文初稿_零配合多Agent写时协调.md',EXP/'results/MILESTONE_v35.md',EXP/'campaign/queue.json',EXP/'campaign/heartbeat.json',EXP/'campaign/recovery.json',EXP/'campaign/research_log.md',EXP/'campaign/daily/2026-12-08.md']
repro_paths=tree(FORMAL)+tree(EXP/'results/lease_crossowner_rowcount_dev_01')
repro_paths += original+code_paths+logs+aux+[EXP/'scripts/build_lease_manifest_v35.py',EXP/'scripts/audit_lease_manifest_v35.py',EXP/'scripts/package_v35.py']
repro_paths=sorted(set(repro_paths),key=rel)
missing=[str(p) for p in source_paths+repro_paths if not p.is_file()]
if missing:raise SystemExit('missing files: '+repr(missing))

def entry(p):
    path=rel(p);tier='mechanism_real_writer_and_isolated_candidate'
    if 'dev_01' in path or 'failed' in path:tier='development_or_failed_mechanism_not_formal'
    if 'real_agent' in path:tier='real_agent_empty'
    return {'path':path,'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':tier}
repro={'schema':'cmu-zero-coordination-reproduction-v1','version':VERSION,'generated_at':'2026-12-08T07:17:20+08:00','formal_result':'experiments/results/lease_crossowner_rowcount/validation.json','entries':[entry(p) for p in repro_paths],'packages':{'source':SOURCE_ZIP.name,'experiments':EXP_ZIP.name},'real_agent':{'cir':None,'delta':None,'pi':None,'pi_obs':None,'wall':None,'tail':None,'throughput':None,'tokens':None,'execution_ready':False}}
REPRO.write_text(json.dumps(repro,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def make_zip(path,paths,rootname):
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in paths:z.write(p,rootname+'/'+rel(p))
make_zip(SOURCE_ZIP,source_paths,f'CMU工作论文_v{VERSION}_源码图件')
make_zip(EXP_ZIP,repro_paths+[REPRO],f'零配合写时协调_v{VERSION}_实验包')
PDF_OUT.write_bytes((PAPER/'main.pdf').read_bytes())

with zipfile.ZipFile(SOURCE_ZIP) as zs,zipfile.ZipFile(EXP_ZIP) as ze:
    snames=set(zs.namelist());enames=set(ze.namelist());crc_source=zs.testzip();crc_exp=ze.testzip()
    sp=lambda p:f'CMU工作论文_v{VERSION}_源码图件/{p}'
    ep=lambda p:f'零配合写时协调_v{VERSION}_实验包/{p}'
    sm=lambda p:json.loads(zs.read(sp(p)))
    em=lambda p:json.loads(ze.read(ep(p)))
    machine=sm('paper/.preview/v35_audit.json');visual=sm('paper/.preview/v35_visual_review.json')
    queue=em('experiments/campaign/queue.json');heart=em('experiments/campaign/heartbeat.json');recovery=em('experiments/campaign/recovery.json')
    val=em('experiments/results/lease_crossowner_rowcount/validation.json');aud=em('experiments/results/lease_crossowner_rowcount/audit.json')
    dev=em('experiments/results/lease_crossowner_rowcount_dev_01/validation.json')
    manifest=em('experiments/results/v35_REPRODUCTION_MANIFEST.json')
    entries_ok=all(sha(ROOT/e['path'])==e['sha256'] and (ROOT/e['path']).stat().st_size==e['bytes'] for e in manifest['entries'])
    log=(EXP/'campaign/logs/lease-manifest-v35-audit.log').read_text()
    chinese=zs.read(sp('论文初稿_零配合多Agent写时协调.md')).decode('utf-8') if sp('论文初稿_零配合多Agent写时协调.md') in snames else ze.read(ep('论文初稿_零配合多Agent写时协调.md')).decode('utf-8')
    checks=[
      ('source_crc',crc_source is None),('experiment_crc',crc_exp is None),
      ('source_pdf',hashlib.sha256(zs.read(sp('paper/main.pdf'))).hexdigest()==sha(PAPER/'main.pdf')=='808ab747ce230711c733660ab3fbaafe9ccf385de89efabf9f66cc4d97868cda'),
      ('versioned_pdf',sha(PDF_OUT)==sha(PAPER/'main.pdf')),
      ('source_tex',hashlib.sha256(zs.read(sp('paper/main.tex'))).hexdigest()=='8ff1ae2420f893af3b3ea2fba69a45b4d1dee69ef439c23bc09afdead12df788'),
      ('paper_machine_43',machine['passed']==machine['total']==43 and machine['pages']==52),
      ('paper_visual_11',visual['status']=='passed' and len(visual['pages_reviewed'])==11 and all(x['pass'] for x in visual['pages_reviewed'])),
      ('figure_five_members',all(sp(f'paper/figures/fig22_rowcount_overflow.{x}') in snames for x in ['png','svg','data.json','alt.txt','export.json'])),
      ('failed_figure_and_audits_retained',all(sp(f'paper/.preview/{x}') in snames for x in ['fig22_rgba_v01.png','fig22_export_v01.json','fig22_alt_v01.txt','v35_audit_failed_01.json']) and em('experiments/results/lease_crossowner_rowcount/audit_failed_01.json')['checks_passed']==34),
      ('formal_counts',val['checks_passed']==val['checks_total']==1798 and aud['checks_passed']==aud['checks_total']==35),
      ('formal_hashes',hashlib.sha256(ze.read(ep('experiments/results/lease_crossowner_rowcount/validation.json'))).hexdigest()=='03f1e2bdb003f35138b30d105a6de32cce9399542bb57606344556e36d996ba8' and hashlib.sha256(ze.read(ep('experiments/results/lease_crossowner_rowcount/audit.json'))).hexdigest()=='66c86e675e53bfa0d2669c33366ed523c3a56286592587c24bde6ad3fb119f77'),
      ('raw_1046',val['raw_runs']==1046 and val['raw_runs_sha256']=='366977bcaac3c2d8eb19fb4d673e7cb11fc0eb2769739bc26001ac6711cc39b9'),
      ('core_split',val['core_outcomes']=={'correct_admission':70,'true_refusal':42,'overflow_refusal':56,'path_refusal':14,'rows':182,'infrastructure_errors':0}),
      ('manifest_12062',len([x for x in ze.read(ep('experiments/results/lease_crossowner_rowcount/ARTIFACT_MANIFEST.jsonl')).decode().splitlines() if x])==12062),
      ('member_semantic',em('experiments/results/lease_crossowner_rowcount/MANIFEST_AUDIT.json')['passed']),
      ('member_independent_19','"checks_passed": 19' in log and '"checks_total": 19' in log),
      ('repro_entries',entries_ok and len(manifest['entries'])==len(repro_paths)),
      ('development_and_failure_dirs',dev['raw_runs']==43 and dev['checks_passed']==dev['checks_total']==171 and any('/lease_crossowner_rowcount_dev_01/audit_failed_01.json' in n for n in enames) and any('/rowcount-driver-failed-01.py' in n for n in enames)),
      ('queue_52_0_1',queue['counts']=={'completed':52,'in_progress':0,'pending':1} and next(x for x in queue['tasks'] if x['id']=='crossowner-rowcount-overflow-robustness')['status']=='completed' and next(x for x in queue['tasks'] if x['id']=='crossowner-rowcount-nonopen-robustness')['status']=='pending'),
      ('recovery_v35',heart['last_complete_id']=='crossowner-rowcount-overflow-robustness' and recovery['paper_pages']==52 and recovery['last_completed']=='crossowner-rowcount-overflow-robustness'),
      ('chinese_v35_appendix','52 页、21 个正文图' in chinese and 'full-suite-40.log' in chinese and 'v0.7–v0.35' in chinese and '1798/1798' in chinese),
      ('unpromoted',len(val['metadata']['candidate_builds'])==6 and all(not m['promoted'] and m['original_nonlease_sha256']==m['candidate_nonlease_sha256'] for m in val['metadata']['candidate_builds']) and val['promoted'] is False),
      ('real_agent_null',agent_null(val['real_agent_results']) and agent_null(aud['real_agent_results']) and not manifest['real_agent']['execution_ready'] and all(value is None for key,value in manifest['real_agent'].items() if key!='execution_ready')),
    ]
report={'schema':'cmu-package-audit-v1','version':VERSION,'status':'passed' if all(x for _,x in checks) else 'failed','source_members':len(snames),'experiment_members':len(enames),'source_zip_sha256':sha(SOURCE_ZIP),'experiment_zip_sha256':sha(EXP_ZIP),'checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks],'real_agent_execution':False}
AUDIT_OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
sum_paths=[SOURCE_ZIP,EXP_ZIP,PDF_OUT,PAPER/'main.pdf',PAPER/'main.tex',ROOT/'论文初稿_零配合多Agent写时协调.md',REPRO,AUDIT_OUT,EXP/'results/MILESTONE_v35.md',FORMAL/'validation.json',FORMAL/'audit.json',FORMAL/'runs.jsonl',FORMAL/'PREREGISTRATION.json',FORMAL/'ARTIFACT_MANIFEST.jsonl',FORMAL/'MANIFEST_AUDIT.json',PAPER/'.preview/v35_audit.json',PAPER/'.preview/v35_visual_review.json',EXP/'campaign/logs/full-suite-40.log']
SUMS.write_text('\n'.join(f'{sha(p)}  {rel(p)}' for p in sum_paths)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'checks':f"{report['checks_passed']}/{report['checks_total']}",'source_members':len(snames),'experiment_members':len(enames),'source_zip':str(SOURCE_ZIP),'source_sha256':sha(SOURCE_ZIP),'experiment_zip':str(EXP_ZIP),'experiment_sha256':sha(EXP_ZIP),'reproduction_entries':len(repro_paths),'package_audit':str(AUDIT_OUT),'sha256sums':str(SUMS)},ensure_ascii=False,indent=2))
raise SystemExit(0 if report['status']=='passed' else 1)
