#!/usr/bin/env python3
"""Freeze v0.41 manifests and incrementally update the audited v0.40 packages."""
import collections, hashlib, json, os, shutil, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; EXP=ROOT/'experiments'; PAPER=ROOT/'paper'; RESULT=EXP/'results/lease_nonopen_overlap_ttl_alias'
OUT=EXP/'results'; LOG=EXP/'campaign/logs'
BASE_EXP=ROOT/'零配合写时协调_v0.40_实验包.zip'; BASE_PAPER=ROOT/'CMU工作论文_v0.40_源码图件.zip'
EXP_ZIP=ROOT/'零配合写时协调_v0.41_实验包.zip'; PAPER_ZIP=ROOT/'CMU工作论文_v0.41_源码图件.zip'
VERSION_PDF=OUT/'CMU工作论文_v0.41_TTL跨到期与符号链接别名.pdf'
REAL={'cir':None,'delta':None,'pi':None,'pi_obs':None,'wall':None,'tail':None,'throughput':None,'tokens':None,'execution_ready':False}
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p): return json.loads(Path(p).read_text())
def dump(p,x): Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def safe(n): return n and not n.startswith('/') and '..' not in Path(n).parts

# Formal-result member manifest, excluding the two self-referential audit files.
manifest_path=RESULT/'ARTIFACT_MANIFEST.jsonl'; manifest_audit_path=RESULT/'MANIFEST_AUDIT.json'
def formal_files():
    return sorted(p for p in RESULT.rglob('*') if p.is_file() and p not in (manifest_path,manifest_audit_path))
files=formal_files(); rows=[{'path':str(p.relative_to(RESULT)),'bytes':p.stat().st_size,'sha256':sha(p)} for p in files]
manifest_path.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in rows),encoding='utf-8')
validation=load(RESULT/'validation.json'); audit=load(RESULT/'audit.json'); policy=load(RESULT/'POLICY_ANALYSIS.json')
manifest_rows=[json.loads(x) for x in manifest_path.read_text().splitlines() if x]
checks=[]
def check(name,ok,obs,exp): checks.append({'name':name,'passed':bool(ok),'observed':obs,'expected':exp})
check('unique_paths',len({x['path'] for x in manifest_rows})==len(manifest_rows),len(manifest_rows),len({x['path'] for x in manifest_rows}))
disk={str(p.relative_to(RESULT)):p for p in formal_files()}; listed={x['path']:x for x in manifest_rows}
check('exact_member_set',set(disk)==set(listed),len(disk),len(listed))
bad=[k for k,p in disk.items() if k not in listed or listed[k]['bytes']!=p.stat().st_size or listed[k]['sha256']!=sha(p)]
check('all_member_hashes',not bad,bad,[])
raw_records=[json.loads(x) for x in (RESULT/'runs.jsonl').read_text().splitlines() if x]
check('raw_count',len(raw_records)==72,len(raw_records),72)
check('attempt_count',sum(r['writer_attempts'] for r in raw_records)==324,sum(r['writer_attempts'] for r in raw_records),324)
check('raw_hash',validation['raw_runs_sha256']==audit['raw_runs_sha256']==policy['raw_runs_sha256']==sha(RESULT/'runs.jsonl'),sha(RESULT/'runs.jsonl'),'consistent')
check('validation',validation['status']=='passed' and validation['checks_passed']==validation['checks_total']==370,'370/370','370/370')
check('independent',audit['status']=='passed' and audit['checks_passed']==audit['checks_total']==17 and audit['artifact_members_checked']==5748,'17/17; 5748','17/17; 5748')
check('policy',policy['status']=='passed' and policy['checks_passed']==policy['checks_total']==7,'7/7','7/7')
check('physical',validation['physical_outcomes']=={'correct_admission':200,'stale_occ_backpressure':108,'true_refusal':16},validation['physical_outcomes'],'200/108/16')
check('ttl_alias',all(r['ttl_timing_ok'] and r['alias_semantics_ok'] for r in raw_records),'all records',True)
snap=[('driver_snapshot.py','lease_nonopen_overlap_ttl_alias.py'),('audit_snapshot.py','lease_nonopen_overlap_ttl_alias_audit.py'),('policy_snapshot.py','lease_nonopen_overlap_ttl_alias_policy.py')]
check('snapshots',all(sha(RESULT/a)==sha(EXP/'pipeline'/b) for a,b in snap),'three snapshots',True)
check('frozen',validation['frozen_before']==validation['frozen_after'] and all(sha(p)==h for p,h in validation['frozen_after'].items()),'unchanged',True)
check('real_agent_null',all(v is None for k,v in validation['real_agent'].items() if k!='execution_ready') and validation['real_agent']['execution_ready'] is False,validation['real_agent'],'all null/false')
check('unpromoted',validation['promoted'] is False,False,False)
manifest_audit={'schema':'lease-nonopen-overlap-ttl-alias-manifest-audit-v1','status':'passed' if all(x['passed'] for x in checks) else 'failed',
                'members':len(manifest_rows),'checks':checks,'checks_passed':sum(x['passed'] for x in checks),'checks_total':len(checks),
                'manifest_sha256':sha(manifest_path),'raw_runs_sha256':sha(RESULT/'runs.jsonl'),'real_agent':REAL,'promoted':False}
dump(manifest_audit_path,manifest_audit)
if manifest_audit['status']!='passed': raise SystemExit('manifest audit failed')

readme=EXP/'README_v41.txt'
readme.write_text('''v0.41 — non-synchronous open × TTL × symbolic-link aliases\n\nFormal: 72 records / 324 close attempts; 200 commits / 108 stale OCC / 16 AST refusals.\nValidation: 370/370; independent audit: 17/17 over 5,748 record artifacts; policy: 7/7.\nSpecialized tests: 12/12; full suite: 288/288 in 161.238 s. Paper: 61 pages; machine audit 46/46.\n\nReproduce with the fixed seed 2026120830 and the snapshots in results/lease_nonopen_overlap_ttl_alias/.\nThe development directory and all failed harness/auditor/build logs are retained separately.\nThe experiment ZIP is an incremental update of the frozen v0.40 experiment ZIP; historical results are not re-executed.\nThe paper ZIP replaces only the current paper, verification and checklist files while retaining frozen figure sources.\nExternal SHA256SUMS and v41_PACKAGE_AUDIT.json are deliberately outside the ZIPs to avoid self-reference.\nReal Agent CIR/Delta/Pi/Pi_obs/wall/tail/throughput/tokens remain null; execution_ready=false.\nPrimary conference target: SAIS 2027; submission is not ready until the checklist gates pass.\n''',encoding='utf-8')
chinese_copy=OUT/'chinese_draft_v41.md'; shutil.copy2(ROOT/'论文初稿_零配合多Agent写时协调.md',chinese_copy)

# Experiment updates use the same archive root as the frozen v0.40 package.
updates={}
def add(arc,path): updates[str(arc)]=Path(path)
for p in sorted(RESULT.rglob('*')):
    if p.is_file(): add(str(p.relative_to(EXP)),p)
dev=EXP/'results/lease_nonopen_overlap_ttl_alias_dev_01'
for p in sorted(dev.rglob('*')):
    if p.is_file(): add(str(p.relative_to(EXP)),p)
for name in ['lease_nonopen_overlap_ttl_alias.py','lease_nonopen_overlap_ttl_alias_audit.py','lease_nonopen_overlap_ttl_alias_policy.py','package_v41.py']:
    add('pipeline/'+name,EXP/'pipeline'/name)
add('tests/test_lease_nonopen_overlap_ttl_alias.py',EXP/'tests/test_lease_nonopen_overlap_ttl_alias.py')
log_names=['full-suite-48.log','full-suite-49.log']
log_names += [p.name for p in LOG.glob('nonopen-overlap-ttl-alias*.log')]
log_names += [p.name for p in LOG.glob('paper-v41-*.log')]
for name in sorted(set(log_names)): add('campaign/logs/'+name,LOG/name)
for rel in ['campaign/queue.json','campaign/heartbeat.json','campaign/recovery.json','campaign/research_log.md','campaign/daily/2026-12-08.md','campaign/conference_target.json','campaign/venue_shortlist.json']:
    add(rel,EXP/rel)
add('campaign/SUBMISSION_CHECKLIST.md',PAPER/'SUBMISSION_CHECKLIST.md')
add('paper_verification/v41_audit.json',PAPER/'.preview/v41_audit.json')
add('paper_verification/v41_visual_review.json',PAPER/'.preview/v41_visual_review.json')
add('results/MILESTONE_v41.md',OUT/'MILESTONE_v41.md')
add('results/chinese_draft_v41.md',chinese_copy)
add('results/'+VERSION_PDF.name,VERSION_PDF)
add('README_v41.txt',readme)
repro={'schema':'v41-reproduction-manifest-v1','version':'0.41','seed':2026120830,
       'baseline':{'experiment_zip':BASE_EXP.name,'experiment_zip_sha256':sha(BASE_EXP),'paper_zip':BASE_PAPER.name,'paper_zip_sha256':sha(BASE_PAPER)},
       'update_members':[{'path':arc,'bytes':p.stat().st_size,'sha256':sha(p)} for arc,p in sorted(updates.items())],
       'formal_result_manifest':'results/lease_nonopen_overlap_ttl_alias/ARTIFACT_MANIFEST.jsonl',
       'formal_result_members':manifest_audit['members'],'manifest_audit':'results/lease_nonopen_overlap_ttl_alias/MANIFEST_AUDIT.json',
       'real_agent':REAL,'promoted':False,'notes':'Development and failed harness/auditor/build evidence retained; no historical experiment re-execution.'}
repro_path=OUT/'v41_REPRODUCTION_MANIFEST.json'; dump(repro_path,repro); add('results/v41_REPRODUCTION_MANIFEST.json',repro_path)

def incremental(base,out,updates,skip=()):
    tmp=out.with_suffix(out.suffix+'.tmp')
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as zout:
        for info in zin.infolist():
            if info.filename in updates or info.filename in skip: continue
            zout.writestr(info,zin.read(info))
        for arc,p in sorted(updates.items()): zout.write(p,arc)
    os.replace(tmp,out)

incremental(BASE_EXP,EXP_ZIP,updates)

paper_updates={}
def padd(arc,path): paper_updates[str(arc)]=Path(path)
padd(VERSION_PDF.name,VERSION_PDF); padd('main.tex',PAPER/'main.tex'); padd('references.bib',PAPER/'references.bib')
padd('audit_v41.py',PAPER/'audit_v41.py'); padd('verification/v41_audit.json',PAPER/'.preview/v41_audit.json')
padd('verification/v41_visual_review.json',PAPER/'.preview/v41_visual_review.json')
padd('SUBMISSION_CHECKLIST.md',PAPER/'SUBMISSION_CHECKLIST.md'); padd('CHINESE_DRAFT_v41.md',chinese_copy)
padd('README_v41.txt',readme)
for name in ['paper-v41-build-01.log','paper-v41-build-02-pass1.log','paper-v41-build-02-pass2.log','paper-v41-build-03.log','paper-v41-build-04.log','paper-v41-build-05.log','paper-v41-audit-01.log','paper-v41-audit-02.log','paper-v41-audit-03.log']:
    padd('verification/'+name,PAPER/name)
skip=['CMU工作论文_v0.40_非同步open与部分重叠对抗调度.pdf','verification/v40_audit.json','verification/v40_visual_review.json','audit_v40.py','README_v40.txt','main.tex','references.bib']
incremental(BASE_PAPER,PAPER_ZIP,paper_updates,skip)

# Independent package reread, CRC and content checks.
pchecks=[]
def pcheck(name,ok,obs,exp): pchecks.append({'name':name,'passed':bool(ok),'observed':obs,'expected':exp})
with zipfile.ZipFile(EXP_ZIP) as ez, zipfile.ZipFile(PAPER_ZIP) as pz:
    en=ez.namelist(); pn=pz.namelist(); es=set(en); ps=set(pn)
    pcheck('experiment_unique',len(en)==len(es),len(en),len(es)); pcheck('paper_unique',len(pn)==len(ps),len(pn),len(ps))
    pcheck('experiment_crc',ez.testzip() is None,'all members','CRC ok'); pcheck('paper_crc',pz.testzip() is None,'all members','CRC ok')
    pcheck('experiment_paths',all(safe(x) for x in en),'safe relative paths',True); pcheck('paper_paths',all(safe(x) for x in pn),'safe relative paths',True)
    prefix='results/lease_nonopen_overlap_ttl_alias/'
    for rel in ['runs.jsonl','validation.json','audit.json','POLICY_ANALYSIS.json','PREREGISTRATION.json','ARTIFACT_MANIFEST.jsonl','MANIFEST_AUDIT.json','driver_snapshot.py','audit_snapshot.py','policy_snapshot.py']:
        pcheck('experiment_has_'+rel,prefix+rel in es,prefix+rel,'present')
    pcheck('raw_content',hashlib.sha256(ez.read(prefix+'runs.jsonl')).hexdigest()==sha(RESULT/'runs.jsonl'),sha(RESULT/'runs.jsonl'),'match')
    zval=json.loads(ez.read(prefix+'validation.json')); zaudit=json.loads(ez.read(prefix+'audit.json')); zpol=json.loads(ez.read(prefix+'POLICY_ANALYSIS.json'))
    pcheck('validation_370',zval['status']=='passed' and zval['checks_passed']==zval['checks_total']==370,'370/370','370/370')
    pcheck('audit_17',zaudit['status']=='passed' and zaudit['checks_passed']==zaudit['checks_total']==17 and zaudit['artifact_members_checked']==5748,'17/17; 5748','17/17; 5748')
    pcheck('policy_7',zpol['status']=='passed' and zpol['checks_passed']==zpol['checks_total']==7,'7/7','7/7')
    pcheck('real_agent_null',all(v is None for k,v in zval['real_agent'].items() if k!='execution_ready') and zval['real_agent']['execution_ready'] is False,zval['real_agent'],'all null/false')
    pcheck('v40_baseline_retained','results/lease_nonopen_overlapping_interleavings/runs.jsonl' in es and hashlib.sha256(ez.read('results/lease_nonopen_overlapping_interleavings/runs.jsonl')).hexdigest()=='9b2410df25b1314e02743bfbfb108492b9fc686ac8403ab14c4ad122b7633888','v0.40 frozen','retained')
    pcheck('full_suite',b'Ran 288 tests in 161.238s' in ez.read('campaign/logs/full-suite-49.log') and b'\nOK\n' in ez.read('campaign/logs/full-suite-49.log'),'288/288','passed')
    pcheck('reproduction','results/v41_REPRODUCTION_MANIFEST.json' in es and 'results/MILESTONE_v41.md' in es and 'results/chinese_draft_v41.md' in es,'manifest/milestone/Chinese','present')
    pcheck('paper_pdf',VERSION_PDF.name in ps and hashlib.sha256(pz.read(VERSION_PDF.name)).hexdigest()==sha(VERSION_PDF),sha(VERSION_PDF),'match')
    pcheck('paper_tex',hashlib.sha256(pz.read('main.tex')).hexdigest()==sha(PAPER/'main.tex'),sha(PAPER/'main.tex'),'match')
    pa=json.loads(pz.read('verification/v41_audit.json')); pcheck('paper_audit',pa['passed']==pa['total']==46,'46/46','46/46')
    vr=json.loads(pz.read('verification/v41_visual_review.json')); pcheck('paper_visual',vr['passed'] and len(vr['reviewed_pages'])==10,'10 targeted pages','passed')
    pcheck('conference_checklist','SUBMISSION_CHECKLIST.md' in ps and b'SAIS 2027' in pz.read('SUBMISSION_CHECKLIST.md'),'SAIS checklist','present')
    pcheck('old_current_paper_replaced','CMU工作论文_v0.40_非同步open与部分重叠对抗调度.pdf' not in ps and 'verification/v40_audit.json' not in ps,'old current artifacts absent',True)
package_audit={'schema':'v41-package-audit-v1','status':'passed' if all(x['passed'] for x in pchecks) else 'failed',
               'checks':pchecks,'checks_passed':sum(x['passed'] for x in pchecks),'checks_total':len(pchecks),
               'experiment_zip':EXP_ZIP.name,'experiment_members':len(en),'experiment_bytes':EXP_ZIP.stat().st_size,
               'paper_zip':PAPER_ZIP.name,'paper_members':len(pn),'paper_bytes':PAPER_ZIP.stat().st_size,
               'real_agent':REAL,'promoted':False}
package_audit_path=OUT/'v41_PACKAGE_AUDIT.json'; dump(package_audit_path,package_audit)
if package_audit['status']!='passed': raise SystemExit('package audit failed')
check_files=[EXP_ZIP,PAPER_ZIP,VERSION_PDF,PAPER/'main.tex',ROOT/'论文初稿_零配合多Agent写时协调.md',OUT/'MILESTONE_v41.md',repro_path,package_audit_path,manifest_path,manifest_audit_path,
             RESULT/'runs.jsonl',RESULT/'validation.json',RESULT/'audit.json',RESULT/'POLICY_ANALYSIS.json',RESULT/'PREREGISTRATION.json',
             PAPER/'.preview/v41_audit.json',PAPER/'.preview/v41_visual_review.json',PAPER/'SUBMISSION_CHECKLIST.md',EXP/'campaign/venue_shortlist.json',LOG/'full-suite-49.log']
sums=ROOT/'v0.41_SHA256SUMS.txt'; sums.write_text(''.join(f'{sha(p)}  {p.relative_to(ROOT)}\n' for p in check_files),encoding='utf-8')
print(json.dumps({'status':'passed','manifest_members':manifest_audit['members'],'manifest_checks':f"{manifest_audit['checks_passed']}/{manifest_audit['checks_total']}",
                  'package_checks':f"{package_audit['checks_passed']}/{package_audit['checks_total']}",
                  'experiment':{'members':len(en),'bytes':EXP_ZIP.stat().st_size,'sha256':sha(EXP_ZIP)},
                  'paper':{'members':len(pn),'bytes':PAPER_ZIP.stat().st_size,'sha256':sha(PAPER_ZIP)},
                  'reproduction_sha256':sha(repro_path),'package_audit_sha256':sha(package_audit_path),'sums_sha256':sha(sums)},ensure_ascii=False,indent=2))
