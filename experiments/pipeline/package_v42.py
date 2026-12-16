#!/usr/bin/env python3
"""Incrementally freeze and independently audit the v0.42 evidence packages."""
import hashlib,json,os,shutil,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; EXP=ROOT/'experiments'; PAPER=ROOT/'paper'; RESULT=EXP/'results/protocol_baseline_study'; OUT=EXP/'results'; LOG=EXP/'campaign/logs'
BASE_EXP=ROOT/'零配合写时协调_v0.41_实验包.zip'; BASE_PAPER=ROOT/'CMU工作论文_v0.41_源码图件.zip'
EXP_ZIP=ROOT/'零配合写时协调_v0.42_实验包.zip'; PAPER_ZIP=ROOT/'CMU工作论文_v0.42_源码图件.zip'
VERSION_PDF=OUT/'CMU工作论文_v0.42_强Protocol-only基线.pdf'; MAN=RESULT/'ARTIFACT_MANIFEST.jsonl'; MAUD=RESULT/'MANIFEST_AUDIT.json'
REAL={'CIR':None,'Delta':None,'Pi':None,'Pi_obs':None,'wall':None,'tail':None,'throughput':None,'tokens':None,'execution_ready':False}
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p): return json.loads(Path(p).read_text())
def dump(p,x): Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def safe(n): return bool(n) and not n.startswith('/') and '..' not in Path(n).parts
def real_null(d): return all(v is None for v in d.values())
# Verify the frozen per-file manifest before reading any archive.
rows=[json.loads(x) for x in MAN.read_text().splitlines() if x]; listed={x['path']:x for x in rows}
disk={str(p.relative_to(RESULT)):p for p in RESULT.rglob('*') if p.is_file() and p not in (MAN,MAUD)}
assert len(rows)==len(listed)==956 and set(disk)==set(listed)
assert all(listed[k]['bytes']==p.stat().st_size and listed[k]['sha256']==sha(p) for k,p in disk.items())
validation=load(RESULT/'validation.json'); audit=load(RESULT/'audit.json'); ma=load(MAUD); pre=load(RESULT/'PREREGISTRATION.json')
assert validation['checks_passed']==validation['checks_total']==474 and audit['checks_passed']==audit['checks_total']==25
assert ma['checks_passed']==ma['checks_total']==15 and ma['manifest_sha256']==sha(MAN)
readme=EXP/'README_v42.txt'
readme.write_text('''v0.42 — strong protocol-only shared-workspace baseline\n\nFormal: 42 runs / 84 concurrent local episodes; six blocks x seven cells.\nOutcomes: 30 gate passes, 12 valid task failures, 12 semantic escapes; all 18 compatible runs pass.\nValidation: 474/474; independent audit: 25/25 over 468 required artifacts; manifest: 956 files, 15/15.\nSpecialized tests: 11/11; full suite: 299/299 in 163.105 s. Paper: 62 pages; machine audit 52/52; 11 targeted visual pages.\n\nReproduce with study seed 2026120842 and the snapshots in results/protocol_baseline_study/.\nDevelopment dev-01/dev-02 failures and dev-03=89/89 are retained separately from formal counts.\nThe experiment ZIP incrementally updates the frozen v0.41 ZIP; historical experiments are not re-executed.\nThe paper ZIP retains frozen figures and replaces only the current paper, verification, logs and checklist.\nExternal SHA256SUMS and v42_PACKAGE_AUDIT.json are outside the ZIPs to avoid self-reference.\nFixture gate pass is not CIR; protocol finish is not task success; deterministic repeats are not independent tasks.\nReal Agent CIR/Delta/Pi/Pi_obs/wall/tail/throughput/tokens remain null; execution_ready=false.\nPrimary target: SAIS 2027. The 62-page working paper is not a submission-ready 13-page anonymous conference paper.\n''',encoding='utf-8')
chinese_copy=OUT/'chinese_draft_v42.md'; shutil.copy2(ROOT/'论文初稿_零配合多Agent写时协调.md',chinese_copy)
updates={}
def add(arc,path):
    p=Path(path); assert p.is_file(),p; updates[str(arc)]=p
for p in sorted(RESULT.rglob('*')):
    if p.is_file(): add(str(p.relative_to(EXP)),p)
for devname in ['protocol_baseline_study_dev_01','protocol_baseline_study_dev_02','protocol_baseline_study_dev_03']:
    for p in sorted((EXP/'results'/devname).rglob('*')):
        if p.is_file(): add(str(p.relative_to(EXP)),p)
for name in ['protocol_baseline_study.py','protocol_baseline_audit.py','protocol_baseline_manifest.py','package_v42.py']:
    add('pipeline/'+name,EXP/'pipeline'/name)
for rel in ['tests/fixtures/protocol_study_worker.py','tests/fixtures/protocol_study_gate.py','tests/test_protocol_baseline_study.py']:
    add(rel,EXP/rel)
log_names=['protocol-baseline-dev-01.log','protocol-baseline-dev-02.log','protocol-baseline-dev-03.log','protocol-baseline-formal-01.log','protocol-baseline-audit-01.log','protocol-baseline-manifest-01.log','protocol-baseline-manifest-02.log','protocol-baseline-tests-01.log','protocol-baseline-tests-02.log','full-suite-50.log']
for name in log_names: add('campaign/logs/'+name,LOG/name)
for rel in ['campaign/queue.json','campaign/heartbeat.json','campaign/recovery.json','campaign/research_log.md','campaign/daily/2026-12-08.md','campaign/conference_target.json','campaign/venue_shortlist.json']:
    add(rel,EXP/rel)
add('campaign/SUBMISSION_CHECKLIST.md',PAPER/'SUBMISSION_CHECKLIST.md')
add('paper_verification/v42_audit.json',PAPER/'.preview/v42_audit.json'); add('paper_verification/v42_visual_review.json',PAPER/'.preview/v42_visual_review.json')
add('results/MILESTONE_v42.md',OUT/'MILESTONE_v42.md'); add('results/chinese_draft_v42.md',chinese_copy); add('results/'+VERSION_PDF.name,VERSION_PDF); add('README_v42.txt',readme)
repro={'schema':'v42-reproduction-manifest-v1','version':'0.42','study_seed':2026120842,'runner_seed':20261207,
       'baseline':{'experiment_zip':BASE_EXP.name,'experiment_zip_sha256':sha(BASE_EXP),'paper_zip':BASE_PAPER.name,'paper_zip_sha256':sha(BASE_PAPER)},
       'update_members':[{'path':arc,'bytes':p.stat().st_size,'sha256':sha(p)} for arc,p in sorted(updates.items())],
       'formal_result_manifest':'results/protocol_baseline_study/ARTIFACT_MANIFEST.jsonl','formal_result_members':ma['members'],
       'manifest_audit':'results/protocol_baseline_study/MANIFEST_AUDIT.json','real_agent_results':REAL,
       'notes':'Deterministic fixture plus real WGA1 in C; development failures retained; no historical experiment re-execution; campaign files capture the pre-seal state.'}
repro_path=OUT/'v42_REPRODUCTION_MANIFEST.json'; dump(repro_path,repro); add('results/v42_REPRODUCTION_MANIFEST.json',repro_path)
def incremental(base,out,changes,skip=()):
    tmp=out.with_suffix(out.suffix+'.tmp')
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as zout:
        for info in zin.infolist():
            if info.filename in changes or info.filename in skip: continue
            zout.writestr(info,zin.read(info))
        for arc,p in sorted(changes.items()): zout.write(p,arc)
    os.replace(tmp,out)
incremental(BASE_EXP,EXP_ZIP,updates)
paper_updates={}
def padd(arc,path):
    p=Path(path); assert p.is_file(),p; paper_updates[str(arc)]=p
padd(VERSION_PDF.name,VERSION_PDF); padd('main.tex',PAPER/'main.tex'); padd('references.bib',PAPER/'references.bib')
padd('audit_v42.py',PAPER/'audit_v42.py'); padd('verification/v42_audit.json',PAPER/'.preview/v42_audit.json'); padd('verification/v42_visual_review.json',PAPER/'.preview/v42_visual_review.json')
padd('SUBMISSION_CHECKLIST.md',PAPER/'SUBMISSION_CHECKLIST.md'); padd('CHINESE_DRAFT_v42.md',chinese_copy); padd('README_v42.txt',readme)
for name in ['paper-v42-build-01-pass1.log','paper-v42-build-01-bibtex.log','paper-v42-build-01-pass2.log','paper-v42-build-01.log','paper-v42-build-02-pass1.log','paper-v42-build-02.log','paper-v42-audit-01.log']:
    padd('verification/'+name,PAPER/name)
skip=['CMU工作论文_v0.41_TTL跨到期与符号链接别名.pdf','verification/v41_audit.json','verification/v41_visual_review.json','audit_v41.py','README_v41.txt','CHINESE_DRAFT_v41.md','main.tex','references.bib']
incremental(BASE_PAPER,PAPER_ZIP,paper_updates,skip)
# Full package reread, CRC, member content, frozen baselines and evidence boundaries.
checks=[]
def ck(name,ok,obs,exp): checks.append({'name':name,'passed':bool(ok),'observed':obs,'expected':exp})
with zipfile.ZipFile(EXP_ZIP) as ez, zipfile.ZipFile(PAPER_ZIP) as pz:
    en=ez.namelist(); pn=pz.namelist(); es=set(en); ps=set(pn)
    ck('experiment_unique',len(en)==len(es),len(en),len(es)); ck('paper_unique',len(pn)==len(ps),len(pn),len(ps))
    ck('experiment_crc',ez.testzip() is None,'all members','CRC ok'); ck('paper_crc',pz.testzip() is None,'all members','CRC ok')
    ck('experiment_paths',all(safe(x) for x in en),'safe relative paths',True); ck('paper_paths',all(safe(x) for x in pn),'safe relative paths',True)
    prefix='results/protocol_baseline_study/'
    for rel in ['runs.jsonl','validation.json','audit.json','PREREGISTRATION.json','ARTIFACT_MANIFEST.jsonl','MANIFEST_AUDIT.json','driver_snapshot.py','worker_snapshot.py','gate_snapshot.py']:
        ck('experiment_has_'+rel,prefix+rel in es,prefix+rel,'present')
    ck('raw_content',hashlib.sha256(ez.read(prefix+'runs.jsonl')).hexdigest()==sha(RESULT/'runs.jsonl'),sha(RESULT/'runs.jsonl'),'match')
    zval=json.loads(ez.read(prefix+'validation.json')); zaudit=json.loads(ez.read(prefix+'audit.json')); zma=json.loads(ez.read(prefix+'MANIFEST_AUDIT.json'))
    ck('validation_474',zval['status']=='passed' and zval['checks_passed']==zval['checks_total']==474,'474/474','474/474')
    ck('audit_25',zaudit['status']=='passed' and zaudit['checks_passed']==zaudit['checks_total']==25 and zaudit['required_artifact_members_checked']==468,'25/25;468','25/25;468')
    ck('manifest_956',zma['status']=='passed' and zma['checks_passed']==zma['checks_total']==15 and zma['members']==956,'956;15/15','956;15/15')
    ck('zip_manifest_hashes',all(hashlib.sha256(ez.read(prefix+r['path'])).hexdigest()==r['sha256'] for r in rows),len(rows),'all 956 member hashes match')
    ck('real_agent_null',real_null(zval['real_agent_results']) and zval['execution_ready'] is False,zval['real_agent_results'],'all null/false')
    ck('v41_baseline_retained',hashlib.sha256(ez.read('results/lease_nonopen_overlap_ttl_alias/runs.jsonl')).hexdigest()=='a6d7d2cb22cb811f09e74ad1a846b0b8ba54656a662647f941a8a38085a3ec8a','v0.41 frozen','retained')
    ck('v40_baseline_retained',hashlib.sha256(ez.read('results/lease_nonopen_overlapping_interleavings/runs.jsonl')).hexdigest()=='9b2410df25b1314e02743bfbfb108492b9fc686ac8403ab14c4ad122b7633888','v0.40 frozen','retained')
    ck('full_suite',b'Ran 299 tests in 163.105s' in ez.read('campaign/logs/full-suite-50.log') and b'\nOK\n' in ez.read('campaign/logs/full-suite-50.log'),'299/299','passed')
    ck('development_failures',b'FileNotFoundError' in ez.read('campaign/logs/protocol-baseline-dev-01.log') and b'keys must be str' in ez.read('campaign/logs/protocol-baseline-dev-02.log') and 'results/protocol_baseline_study_dev_03/validation.json' in es,'dev failures and dev-03','retained')
    ck('reproduction','results/v42_REPRODUCTION_MANIFEST.json' in es and 'results/MILESTONE_v42.md' in es and 'results/chinese_draft_v42.md' in es,'manifest/milestone/Chinese','present')
    ck('paper_pdf',VERSION_PDF.name in ps and hashlib.sha256(pz.read(VERSION_PDF.name)).hexdigest()==sha(VERSION_PDF),sha(VERSION_PDF),'match')
    ck('paper_tex',hashlib.sha256(pz.read('main.tex')).hexdigest()==sha(PAPER/'main.tex'),sha(PAPER/'main.tex'),'match')
    pa=json.loads(pz.read('verification/v42_audit.json')); ck('paper_audit',pa['passed']==pa['total']==52,'52/52','52/52')
    vr=json.loads(pz.read('verification/v42_visual_review.json')); ck('paper_visual',vr['passed'] and len(vr['reviewed_pages'])==11,'11 targeted pages','passed')
    checklist=pz.read('SUBMISSION_CHECKLIST.md').decode(); ck('conference_checklist','SAIS 2027' in checklist and '62 页 CMU v0.42' in checklist and '[x] 强 protocol-only' in checklist,'updated checklist','present')
    ck('old_current_paper_replaced','CMU工作论文_v0.41_TTL跨到期与符号链接别名.pdf' not in ps and 'verification/v41_audit.json' not in ps,'old current artifacts absent',True)
    ck('chinese_backfill','v0.42' in pz.read('CHINESE_DRAFT_v42.md').decode() and '9b0b8e3dd41640ebf34e4093ea237f3c24b5519e026defae90072a5d35b48e6d' in pz.read('CHINESE_DRAFT_v42.md').decode(),'v0.42 hash chain','present')
    queue=json.loads(ez.read('campaign/queue.json')); ck('campaign_next',queue['counts']=={'completed':59,'in_progress':1,'pending':1} and any(t['id']=='sais-anonymous-13-page-and-open-science' and t['status']=='pending' for t in queue['tasks']),'59/1/1; SAIS next','present')
package_audit={'schema':'v42-package-audit-v1','status':'passed' if all(x['passed'] for x in checks) else 'failed','checks':checks,
               'checks_passed':sum(x['passed'] for x in checks),'checks_total':len(checks),'experiment_zip':EXP_ZIP.name,
               'experiment_members':len(en),'experiment_bytes':EXP_ZIP.stat().st_size,'paper_zip':PAPER_ZIP.name,
               'paper_members':len(pn),'paper_bytes':PAPER_ZIP.stat().st_size,'real_agent_results':REAL}
package_audit_path=OUT/'v42_PACKAGE_AUDIT.json'; dump(package_audit_path,package_audit)
if package_audit['status']!='passed': raise SystemExit('package audit failed')
check_files=[EXP_ZIP,PAPER_ZIP,VERSION_PDF,PAPER/'main.tex',ROOT/'论文初稿_零配合多Agent写时协调.md',OUT/'MILESTONE_v42.md',repro_path,package_audit_path,MAN,MAUD,
             RESULT/'runs.jsonl',RESULT/'validation.json',RESULT/'audit.json',RESULT/'PREREGISTRATION.json',PAPER/'.preview/v42_audit.json',PAPER/'.preview/v42_visual_review.json',
             PAPER/'SUBMISSION_CHECKLIST.md',EXP/'campaign/venue_shortlist.json',LOG/'full-suite-50.log',LOG/'protocol-baseline-tests-02.log',LOG/'protocol-baseline-formal-01.log',LOG/'protocol-baseline-audit-01.log',LOG/'protocol-baseline-manifest-02.log']
sums=ROOT/'v0.42_SHA256SUMS.txt'; sums.write_text(''.join(f'{sha(p)}  {p.relative_to(ROOT)}\n' for p in check_files),encoding='utf-8')
print(json.dumps({'status':'passed','manifest_members':ma['members'],'package_checks':f"{package_audit['checks_passed']}/{package_audit['checks_total']}",
                  'experiment':{'members':len(en),'bytes':EXP_ZIP.stat().st_size,'sha256':sha(EXP_ZIP)},'paper':{'members':len(pn),'bytes':PAPER_ZIP.stat().st_size,'sha256':sha(PAPER_ZIP)},
                  'reproduction_sha256':sha(repro_path),'package_audit_sha256':sha(package_audit_path),'sums_sha256':sha(sums)},ensure_ascii=False,indent=2))
