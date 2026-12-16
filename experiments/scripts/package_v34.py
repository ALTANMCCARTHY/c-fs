#!/usr/bin/env python3
"""Freeze and independently audit the v0.34 paper, source and experiment bundles."""
import hashlib,json,shutil,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
EXP=ROOT/'experiments'; PAPER=ROOT/'paper'; FORMAL=EXP/'results/lease_crossowner_propagation'
VERSION='0.34'; V='34'
SOURCE_ZIP=ROOT/f'CMU工作论文_v{VERSION}_源码图件.zip'
EXP_ZIP=ROOT/f'零配合写时协调_v{VERSION}_实验包.zip'
PDF_OUT=ROOT/f'CMU工作论文_零配合多Agent写时协调_v{VERSION}.pdf'
REPRO=EXP/f'results/v{V}_REPRODUCTION_MANIFEST.json'
AUDIT_OUT=EXP/f'results/v{V}_PACKAGE_AUDIT.json'
SUMS=ROOT/f'v{VERSION}_SHA256SUMS.txt'
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rel(p):return Path(p).resolve().relative_to(ROOT).as_posix()
def tree(d):return sorted(p for p in Path(d).rglob('*') if p.is_file() and not p.is_symlink())

v=json.loads((FORMAL/'validation.json').read_text())
a=json.loads((FORMAL/'audit.json').read_text())
original=[Path(x['path']) for x in v['metadata']['original_hashes'].values()]
original += [Path(v['metadata'][k]) for k in ['moa1_c','moa1_so','symbol_diff']]
source_paths=[PAPER/'main.tex',PAPER/'main.bbl',PAPER/'main.pdf',PAPER/'make_fig21_propagation.py',PAPER/'audit_v34.py',PAPER/'.preview/v34_audit.json',PAPER/'.preview/v34_visual_review.json',PAPER/'.preview/v34_audit_failed_01.json']
source_paths += [PAPER/f'figures/fig21_full_propagation.{x}' for x in ['png','svg','data.json','alt.txt','export.json']]
source_paths += [PAPER/f'.preview/v34_final_p{n:02d}.png' for n in [1,13,14,15,44,46,47,48]]
code_paths=[EXP/'pipeline/lease_crossowner_propagation.py',EXP/'pipeline/lease_crossowner_propagation_audit.py',EXP/'tests/test_lease_crossowner_propagation.py',EXP/'pipeline/lease_crossowner_overflow.py',EXP/'pipeline/lease_crossowner_overflow_audit.py',EXP/'tests/test_lease_crossowner_overflow.py',PAPER/'make_fig20_crossowner.py']
source_paths += code_paths
source_paths += [EXP/'scripts/build_lease_manifest_v34.py',EXP/'scripts/audit_lease_manifest_v34.py',EXP/'scripts/package_v34.py']
source_paths += [p for p in original if p.suffix in {'.c','.py','.sh'}]
source_paths=sorted(set(source_paths),key=rel)
log_names=['propagation-dev-01.log','propagation-dev-01-rerun.log','propagation-dev-02.log','propagation-dev-audit-02.log','propagation-formal-01.log','propagation-audit-01.log','propagation-tests-01.log','full-suite-39.log','fig21-propagation-01.log','fig21-propagation-02.log','paper-v34-build-01.log','paper-v34-build-02.log','paper-v34-audit-01.log','paper-v34-audit-02.log','lease-manifest-v34-build-failed-01.log','lease-manifest-v34-build-failed-02.log','lease-manifest-v34-build.log','lease-manifest-v34-audit-failed-01.log','lease-manifest-v34-audit.log']
logs=[EXP/'campaign/logs'/n for n in log_names]
aux=[ROOT/'论文初稿_零配合多Agent写时协调.md',EXP/'results/MILESTONE_v34.md',EXP/'campaign/queue.json',EXP/'campaign/heartbeat.json',EXP/'campaign/recovery.json',EXP/'campaign/research_log.md',EXP/'campaign/daily/2026-12-08.md']
repro_paths=tree(FORMAL)+tree(EXP/'results/lease_crossowner_propagation_dev_01')+tree(EXP/'results/lease_crossowner_propagation_dev_02')
repro_paths += original+code_paths+logs+aux+[EXP/'scripts/build_lease_manifest_v34.py',EXP/'scripts/audit_lease_manifest_v34.py',EXP/'scripts/package_v34.py']
repro_paths=sorted(set(repro_paths),key=rel)
missing=[str(p) for p in source_paths+repro_paths if not p.is_file()]
if missing:raise SystemExit('missing files: '+repr(missing))

def entry(p):
    path=rel(p);tier='mechanism_real_writer_and_isolated_candidate'
    if 'dev_01' in path or 'dev_02' in path:tier='development_mechanism_not_formal'
    if 'real_agent' in path:tier='real_agent_empty'
    return {'path':path,'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':tier}
repro={'schema':'cmu-zero-coordination-reproduction-v1','version':VERSION,'generated_at':'2026-12-08T06:00:03+08:00','formal_result':'experiments/results/lease_crossowner_propagation/validation.json','entries':[entry(p) for p in repro_paths],'packages':{'source':SOURCE_ZIP.name,'experiments':EXP_ZIP.name},'real_agent':{'cir':None,'delta':None,'pi':None,'pi_obs':None,'wall':None,'tail':None,'throughput':None,'tokens':None,'execution_ready':False}}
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
    machine=sm('paper/.preview/v34_audit.json');visual=sm('paper/.preview/v34_visual_review.json')
    queue=em('experiments/campaign/queue.json');heart=em('experiments/campaign/heartbeat.json');recovery=em('experiments/campaign/recovery.json')
    val=em('experiments/results/lease_crossowner_propagation/validation.json');aud=em('experiments/results/lease_crossowner_propagation/audit.json')
    manifest=em('experiments/results/v34_REPRODUCTION_MANIFEST.json')
    entries_ok=all(sha(ROOT/e['path'])==e['sha256'] and (ROOT/e['path']).stat().st_size==e['bytes'] for e in manifest['entries'])
    log=(EXP/'campaign/logs/lease-manifest-v34-audit.log').read_text()
    checks=[
      ('source_crc',crc_source is None),('experiment_crc',crc_exp is None),
      ('source_pdf',hashlib.sha256(zs.read(sp('paper/main.pdf'))).hexdigest()==sha(PAPER/'main.pdf')=='b1649c273260f568e6cbc1005e8403774e74e2d699afa80e2a9a127f549447bb'),
      ('versioned_pdf',sha(PDF_OUT)==sha(PAPER/'main.pdf')),
      ('source_tex',hashlib.sha256(zs.read(sp('paper/main.tex'))).hexdigest()=='21d4456427edceac4d0018ca999a5a18ec9ec034abe9498b261c9667e2c564e3'),
      ('paper_machine_37',machine['passed']==machine['total']==37 and machine['pages']==50),
      ('paper_visual',visual['status']=='passed' and len(visual['pages_reviewed'])==8 and all(x['pass'] for x in visual['pages_reviewed'])),
      ('figure_five_members',all(sp(f'paper/figures/fig21_full_propagation.{x}') in snames for x in ['png','svg','data.json','alt.txt','export.json'])),
      ('formal_counts',val['checks_passed']==val['checks_total']==1049 and aud['checks_passed']==aud['checks_total']==34),
      ('formal_hashes',hashlib.sha256(ze.read(ep('experiments/results/lease_crossowner_propagation/validation.json'))).hexdigest()=='a96ec04121f670e43e6cdde1448076bc4e931cb1aefb27d32d43b5544a9fb7b5' and hashlib.sha256(ze.read(ep('experiments/results/lease_crossowner_propagation/audit.json'))).hexdigest()=='ad20f10a73eb813c2e8d125bfb807f48a969ca292c90fad8b075de8b169ecc51'),
      ('raw_612',val['raw_runs']==612 and val['raw_runs_sha256']=='3a04ab6095302ff446f51ecde16a77410ae22201341d34314899e388e61ec565'),
      ('candidate_split',val['candidate_main']=={'correct_admission':54,'true_refusal':18,'overflow_refusal':120,'path_refusal':18,'rows':210,'infrastructure_errors':0}),
      ('manifest_9401',len(json.loads('['+','.join(ze.read(ep('experiments/results/lease_crossowner_propagation/ARTIFACT_MANIFEST.jsonl')).decode().splitlines())+']'))==9401),
      ('member_semantic',em('experiments/results/lease_crossowner_propagation/MANIFEST_AUDIT.json')['passed']),
      ('member_independent_17','"checks_passed": 17' in log and '"checks_total": 17' in log),
      ('repro_entries',entries_ok and len(manifest['entries'])==len(repro_paths)),
      ('development_full_dirs',any('/lease_crossowner_propagation_dev_01/' in n for n in enames) and any('/lease_crossowner_propagation_dev_02/' in n for n in enames)),
      ('queue_51_0_1',queue['counts']=={'completed':51,'in_progress':0,'pending':1} and next(x for x in queue['tasks'] if x['id']=='crossowner-propagation-full-regression')['status']=='completed'),
      ('recovery_v34',heart['last_complete_id']=='crossowner-propagation-full-regression' and recovery['paper_pages']==50 and recovery['last_completed']=='crossowner-propagation-full-regression'),
      ('unpromoted',all(not m['promoted'] for m in val['candidate_builds'])),
      ('real_agent_null',all(x is None for x in val['real_agent_results'].values()) and all(x is None for x in aud['real_agent_results'].values()) and not manifest['real_agent']['execution_ready']),
    ]
report={'schema':'cmu-package-audit-v1','version':VERSION,'status':'passed' if all(x for _,x in checks) else 'failed','source_members':len(snames),'experiment_members':len(enames),'source_zip_sha256':sha(SOURCE_ZIP),'experiment_zip_sha256':sha(EXP_ZIP),'checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks],'real_agent_execution':False}
AUDIT_OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
sum_paths=[SOURCE_ZIP,EXP_ZIP,PDF_OUT,PAPER/'main.pdf',PAPER/'main.tex',ROOT/'论文初稿_零配合多Agent写时协调.md',REPRO,AUDIT_OUT,EXP/'results/MILESTONE_v34.md',FORMAL/'validation.json',FORMAL/'audit.json',FORMAL/'ARTIFACT_MANIFEST.jsonl',FORMAL/'MANIFEST_AUDIT.json']
SUMS.write_text('\n'.join(f'{sha(p)}  {rel(p)}' for p in sum_paths)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'checks':f"{report['checks_passed']}/{report['checks_total']}",'source_members':len(snames),'experiment_members':len(enames),'source_zip':str(SOURCE_ZIP),'source_sha256':sha(SOURCE_ZIP),'experiment_zip':str(EXP_ZIP),'experiment_sha256':sha(EXP_ZIP),'reproduction_entries':len(repro_paths),'package_audit':str(AUDIT_OUT),'sha256sums':str(SUMS)},ensure_ascii=False,indent=2))
raise SystemExit(0 if report['status']=='passed' else 1)
