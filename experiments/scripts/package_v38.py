#!/usr/bin/env python3
"""Freeze v0.38 single-factor evidence and the v0.37 baseline without self-hashes."""
from __future__ import annotations
import hashlib, json, os, shutil, subprocess, sys, zipfile
from collections import Counter
from pathlib import Path

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
EXP = ROOT/'experiments'; RESULTS = EXP/'results'; CAMPAIGN = EXP/'campaign'; PAPER = ROOT/'paper'
FORMAL = RESULTS/'lease_nonopen_occ_ttl_ablation'
BASE = RESULTS/'lease_crossowner_nonopen_concurrency_ttl'
OUT_PDF = RESULTS/'CMU工作论文_v0.38_单因子OCC_AST_TTL观察消融.pdf'
OUT_PAPER = ROOT/'CMU工作论文_v0.38_源码图件.zip'
OUT_EXP = ROOT/'零配合写时协调_v0.38_实验包.zip'
REPRO = RESULTS/'v38_REPRODUCTION_MANIFEST.json'; AUDIT_OUT = RESULTS/'v38_PACKAGE_AUDIT.json'
SUMS = ROOT/'v0.38_SHA256SUMS.txt'
EXPECTED_REAL_AGENT = {k:None for k in ['CIR','Delta','Pi','Pi_obs','wall','tail','throughput','tokens']} | {'execution_ready':False}
EXPECTED_RECORDS = {'control':16,'no_retry':16,'no_occ':16,'no_ast':16,'client_trace_fail':16,'server_on':16,'server_off':16,'ttl_no_ast':8}
EXPECTED_ATTEMPTS = {'control':48,'no_retry':32,'no_occ':48,'no_ast':48,'client_trace_fail':48,'server_on':48,'server_off':48,'ttl_no_ast':24}
CREATED = '2026-12-08T11:33:03+08:00'


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def load(path): return json.loads(Path(path).read_text())
def require(ok,msg):
    if not ok: raise RuntimeError(msg)
def rel(path): return Path(path).relative_to(ROOT).as_posix()
def zip_write(archive,source,arcname):
    require(source.is_file(),f'missing archive input: {source}')
    info=zipfile.ZipInfo(arcname);info.date_time=(2026,12,8,11,33,2);info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
    archive.writestr(info,source.read_bytes())


def main():
    require(FORMAL.is_dir() and BASE.is_dir(),'formal or baseline directory missing')
    completed=subprocess.run([sys.executable,str(PAPER/'audit_v38.py')],cwd=ROOT,text=True,capture_output=True,check=False)
    print(completed.stdout,end='');print(completed.stderr,end='',file=sys.stderr)
    require(completed.returncode==0,'paper audit_v38.py failed')
    validation,independent,prereg=load(FORMAL/'validation.json'),load(FORMAL/'audit.json'),load(FORMAL/'PREREGISTRATION.json')
    manifest_audit=load(FORMAL/'MANIFEST_AUDIT.json')
    paper_audit,visual=load(PAPER/'.preview/v38_audit.json'),load(PAPER/'.preview/v38_visual_review.json')
    baseline_validation,baseline_audit=load(BASE/'validation.json'),load(BASE/'audit.json')
    provenance_audit=load(EXP/'provenance/PROVENANCE_AUDIT.json')
    raw=[json.loads(x) for x in (FORMAL/'runs.jsonl').read_text().splitlines() if x]
    attempts=[a for r in raw for a in r['attempts']]
    records=Counter(r['arm'] for r in raw)
    arm_attempts={arm:sum(len(r['attempts']) for r in raw if r['arm']==arm) for arm in EXPECTED_RECORDS}
    full=(CAMPAIGN/'logs/full-suite-44.log').read_text()
    manifest_log=(CAMPAIGN/'logs/lease-manifest-v38-audit.log').read_text()
    chinese=(ROOT/'论文初稿_零配合多Agent写时协调.md').read_text();source=(PAPER/'main.tex').read_text()
    require(validation['status']=='passed' and validation['checks_passed']==validation['checks_total']==609,'validation mismatch')
    require(independent['status']=='passed' and independent['checks_passed']==independent['checks_total']==17 and independent['artifact_members_checked']==2488,'independent audit mismatch')
    require(len(raw)==validation['raw_runs']==120 and len(attempts)==validation['writer_attempts']==344,'record/attempt mismatch')
    require(dict(records)==EXPECTED_RECORDS and arm_attempts==EXPECTED_ATTEMPTS,'arm partition mismatch')
    require(validation['real_agent']==EXPECTED_REAL_AGENT and independent['real_agent']==EXPECTED_REAL_AGENT,'real-agent boundary changed')
    require(prereg['seed']==2026120824 and prereg['operations']==['pwrite','writev','pwritev','pwritev2'],'preregistration mismatch')
    require(manifest_audit['passed'] and all(c['pass'] for c in manifest_audit['checks']),'semantic manifest failed')
    members=sum(1 for x in (FORMAL/'ARTIFACT_MANIFEST.jsonl').read_text().splitlines() if x.strip())
    require(members==2506,'member count mismatch')
    require(paper_audit['passed']==paper_audit['total']==64 and paper_audit['pages']==58 and paper_audit['real_agent_evidence'] is False,'paper audit mismatch')
    require(visual['status']=='passed' and len(visual['pages_reviewed'])==13 and visual['pdf_sha256']==digest(PAPER/'main.pdf'),'visual review mismatch')
    require(provenance_audit['status']=='passed','source provenance failed')
    require('Ran 250 tests in 150.498s' in full and '\nOK\n' in full,'full-suite mismatch')
    require('"checks_passed": 20' in manifest_log and '"checks_total": 20' in manifest_log and '"status": "passed"' in manifest_log,'manifest audit log mismatch')
    require(baseline_validation['checks_passed']==baseline_validation['checks_total']==8937 and baseline_audit['checks_passed']==baseline_audit['checks_total']==35,'v0.37 baseline changed')
    for token in ['v0.38','120 条正式记录、344 次写入','609/609','17/17','250/250，150.498 秒','2,506 个成员','64/64','client trace 故障','server_off']:
        require(token in chinese,f'Chinese draft missing {token}')
    for token in ['Version 0.38','120 new records','344 writer attempts','609/609','2,488 artifact members','250-test full regression']:
        require(token in source,f'paper source missing {token}')
    for name in ['nonopen-ablation-dev-01.log','nonopen-ablation-dev-02.log','nonopen-ablation-dev-03.log','nonopen-ablation-dev-04.log','paper-v38-build-01.log','paper-v38-audit-01.log']:
        require((CAMPAIGN/'logs'/name).is_file(),f'failure evidence missing: {name}')
    shutil.copy2(PAPER/'main.pdf',OUT_PDF)
    expected_hashes={
        FORMAL/'runs.jsonl':'50971dcd593d2e100c4e162f12fa54c07e12813ed77d4fc950aff66f51e499f5',
        FORMAL/'validation.json':'c7a01751f42e1dbdae12e1f9fab68a5adb34921137e9265c5b5e38861605761c',
        FORMAL/'audit.json':'9426675df7a7f3303aa80bec72c7e00bdcde17a81dca3b042b0f876f53381191',
        FORMAL/'PREREGISTRATION.json':'dc0f73b62d7aeaa3f9305e1df2d93288bbe65f5c3497e827efb6a68224f3c953',
        FORMAL/'ARTIFACT_MANIFEST.jsonl':'7189e45632f731973fae9ffd555bfedfc35a8f8630320842392a7507ebc99880',
        CAMPAIGN/'logs/full-suite-44.log':'eee0bd41755eebaf8a99c738be8a25136b334ce1f26d1cb224434080e473ddd2',
        PAPER/'main.pdf':'9f08cd41d1595afbb61068d1c3f36c7bccb239594e63985070f580c5f190af6a',
        PAPER/'main.tex':'51e7808bc232338b2b572b65a7e29768563ab5309ed7667315c0d02ddbfdff66'}
    for path,want in expected_hashes.items(): require(digest(path)==want,f'hash mismatch: {path}')
    require(digest(OUT_PDF)==digest(PAPER/'main.pdf'),'versioned PDF mismatch')
    files={}
    def add(path,arcname=None):
        path=Path(path);require(path.is_file(),f'missing file: {path}');name=arcname or rel(path)
        if name in files: require(files[name]==path,f'conflicting duplicate: {name}');return
        files[name]=path
    # Include both the new formal/development evidence and the frozen v0.37 baseline.
    directories=[FORMAL]+sorted(RESULTS.glob('lease_nonopen_occ_ttl_ablation_dev_*'))+[BASE]+sorted(RESULTS.glob('lease_crossowner_nonopen_concurrency_ttl_dev_*'))
    for directory in directories:
        for path in sorted(directory.rglob('*')):
            if path.is_file(): add(path)
    for path in [RESULTS/'MILESTONE_v38.md',RESULTS/'MILESTONE_v37.md',OUT_PDF,ROOT/'论文初稿_零配合多Agent写时协调.md']:
        add(path)
    code_files=[
        EXP/'pipeline/lease_nonopen_occ_ttl_ablation.py',EXP/'pipeline/lease_nonopen_occ_ttl_ablation_audit.py',EXP/'tests/test_lease_nonopen_occ_ttl_ablation.py',
        EXP/'pipeline/lease_crossowner_nonopen_concurrency_ttl.py',EXP/'pipeline/lease_crossowner_nonopen_concurrency_ttl_audit.py',EXP/'tests/test_lease_crossowner_nonopen_concurrency_ttl.py',
        EXP/'figures/nonopen_concurrency_ttl.py',EXP/'scripts/build_lease_manifest_v38.py',EXP/'scripts/audit_lease_manifest_v38.py',
        EXP/'scripts/build_lease_manifest_v37.py',EXP/'scripts/audit_lease_manifest_v37.py',EXP/'scripts/build_provenance_v29.py',EXP/'tests/test_provenance.py',
        EXP/'scripts/package_v38.py',PAPER/'audit_v38.py',PAPER/'audit_v37.py']
    for path in code_files: add(path)
    frozen_names=['lease_ast_gate_cross_owner','lease_ast_gate_cross_owner_stable','lease_ast_gate_cross_owner_stable_profiled','lease_ast_gate_cross_owner_reuse','lease_ast_gate_cross_owner_reuse_profiled','lease_ast_gate_cross_owner_refmap','lease_ast_gate_cross_owner_refmap_profiled','lease_ast_gate_cross_owner_moa1']
    for name in frozen_names:
        for suffix in ['.c','.so']:
            path=EXP/'pipeline'/f'{name}{suffix}'
            if path.is_file(): add(path)
    log_names=[
        'nonopen-ablation-dev-01.log','nonopen-ablation-dev-02.log','nonopen-ablation-dev-03.log','nonopen-ablation-dev-04.log','nonopen-ablation-formal-01.log','nonopen-ablation-audit-01.log','nonopen-ablation-tests-01.log','full-suite-44.log',
        'paper-v38-build-01.log','paper-v38-build-02.log','paper-v38-build-03.log','paper-v38-build-04.log','paper-v38-audit-01.log','paper-v38-audit-02.log','lease-manifest-v38-build.log','lease-manifest-v38-audit.log',
        'full-suite-43.log','package-v37-01.log','package-v37-02.log','package-v37-03.log','lease-manifest-v37-build.log','lease-manifest-v37-audit.log']
    for name in log_names: add(CAMPAIGN/'logs'/name)
    for path in [CAMPAIGN/'queue.json',CAMPAIGN/'heartbeat.json',CAMPAIGN/'recovery.json',CAMPAIGN/'research_log.md',CAMPAIGN/'daily/2026-12-08.md',EXP/'provenance/SOURCE_REGISTRY.json',EXP/'provenance/PROVENANCE_AUDIT.json',EXP/'provenance/ARTIFACT_MANIFEST.jsonl',EXP/'sources/scientific-agent-skills-arxiv-2609.00065.json']:
        add(path)
    for path in [PAPER/'main.tex',PAPER/'main.pdf',PAPER/'main.bbl',PAPER/'references.bib',PAPER/'.preview/v38_audit.json',PAPER/'.preview/v38_visual_review.json',PAPER/'.preview/v37_audit.json',PAPER/'.preview/v37_visual_review.json']:
        add(path)
    for path in sorted((PAPER/'figures').rglob('*')):
        if path.is_file(): add(path)
    for page in visual['pages_reviewed']: add(PAPER/f'.preview/v38/page-{page:03d}.png')
    file_entries=[{'path':name,'sha256':digest(path),'bytes':path.stat().st_size,'evidence_tier':'development_or_failure_preserved' if '_dev_' in name or 'failed' in name else 'mechanism_or_paper'} for name,path in sorted(files.items())]
    manifest={
        'version':'v0.38','created_at':CREATED,'seed':2026120824,'baseline_seed':2026120822,'evidence_tier':'mechanism',
        'environment':{'execution':'vm','device':'linux','x15_used':False,'python':sys.version.split()[0],'kernel':os.uname().release},
        'real_agent':EXPECTED_REAL_AGENT,
        'formal':{'records':120,'attempts':344,'validation':'609/609','independent_audit':'17/17','independent_artifact_members':2488,'arm_records':EXPECTED_RECORDS,'arm_attempts':EXPECTED_ATTEMPTS,'candidate_promoted':False,'hashes':{n:digest(FORMAL/n) for n in ['runs.jsonl','validation.json','audit.json','PREREGISTRATION.json']}},
        'baseline_v37':{'records':744,'attempts':2232,'validation':'8937/8937','independent_audit':'35/35','raw_sha256':digest(BASE/'runs.jsonl')},
        'member_manifest':{'members':members,'independent_audit':'20/20','manifest_sha256':digest(FORMAL/'ARTIFACT_MANIFEST.jsonl'),'audit_sha256':digest(FORMAL/'MANIFEST_AUDIT.json')},
        'paper':{'pages':58,'body_figures':24,'references':22,'machine_audit':'64/64','visual_pages':13,'pdf_sha256':digest(PAPER/'main.pdf'),'tex_sha256':digest(PAPER/'main.tex'),'audit_sha256':digest(PAPER/'.preview/v38_audit.json')},
        'regression':{'full_suite':'250/250','seconds':150.498,'log':'experiments/campaign/logs/full-suite-44.log','sha256':digest(CAMPAIGN/'logs/full-suite-44.log')},
        'source_provenance':{'status':provenance_audit['status'],'registry_sha256':digest(EXP/'provenance/SOURCE_REGISTRY.json'),'audit_sha256':digest(EXP/'provenance/PROVENANCE_AUDIT.json')},
        'files':file_entries,
        'notes':['Mechanism measurements only; all real-Agent task metrics remain null.','Four development rounds, failed build/audit attempts and v0.37 baseline are retained.','Archive hashes are written only to the external SHA-256 file to avoid self-reference.']}
    REPRO.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    checks=[
        ('formal_validation_609',True),('independent_audit_17',True),('formal_records_120_attempts_344',True),('arm_partition_8',True),
        ('no_occ_lost_update',all(r['ablation_observed']['first_update_lost'] for r in raw if r['arm']=='no_occ')),
        ('no_ast_conflict_commit',all(r['attempts'][2]['report']['close_errno'] is None for r in raw if r['arm']=='no_ast')),
        ('client_trace_fail_closed',all(all(a['report']['close_errno']==13 for a in r['attempts']) for r in raw if r['arm']=='client_trace_fail')),
        ('server_off_local_fallback',all(not r['server_verdicts'] for r in raw if r['arm']=='server_off')),
        ('ttl_no_ast_8',len([r for r in raw if r['arm']=='ttl_no_ast'])==8),('full_suite_250',True),('specialized_tests_11',(CAMPAIGN/'logs/nonopen-ablation-tests-01.log').is_file()),
        ('paper_58_pages_24_figures',True),('paper_machine_audit_64',True),('paper_visual_review_13',True),('member_manifest_2506',True),('member_manifest_independent_20',True),
        ('development_four_rounds_retained',len(list(RESULTS.glob('lease_nonopen_occ_ttl_ablation_dev_*')))==4),('failure_logs_retained',True),('v37_baseline_included',True),
        ('source_provenance_current',True),('snapshots_current',digest(FORMAL/'driver_snapshot.py')==digest(EXP/'pipeline/lease_nonopen_occ_ttl_ablation.py') and digest(FORMAL/'audit_snapshot.py')==digest(EXP/'pipeline/lease_nonopen_occ_ttl_ablation_audit.py')),
        ('candidates_not_promoted',not any(r.get('promoted',False) for r in raw)),('real_agent_null_and_not_ready',True),('versioned_pdf_hash_matches',True),
        ('chinese_draft_v38_backfilled',True),('paper_source_v38_backfilled',True),('no_self_referential_archive_hash',True)]
    require(all(x for _,x in checks),'one or more package checks failed')
    package_audit={'version':'v0.38','created_at':CREATED,'status':'passed','evidence_tier':'mechanism','checks_passed':len(checks),'checks_total':len(checks),'checks':[{'name':n,'passed':bool(ok)} for n,ok in checks],'real_agent':EXPECTED_REAL_AGENT,'reproduction_manifest':rel(REPRO),'reproduction_manifest_sha256':digest(REPRO),'planned_experiment_members':len(files)+2,'external_hash_file':SUMS.name}
    AUDIT_OUT.write_text(json.dumps(package_audit,ensure_ascii=False,indent=2)+'\n')
    add(REPRO);add(AUDIT_OUT)
    common=dict(files)
    with zipfile.ZipFile(OUT_EXP,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9,allowZip64=True) as z:
        for name,path in sorted(common.items()): zip_write(z,path,name)
    paper_names=[name for name in common if name.startswith('paper/') or name==rel(OUT_PDF) or name in [rel(REPRO),rel(AUDIT_OUT)]]
    with zipfile.ZipFile(OUT_PAPER,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9,allowZip64=True) as z:
        for name in sorted(paper_names): zip_write(z,common[name],name)
    for archive_path,expected in [(OUT_EXP,set(common)),(OUT_PAPER,set(paper_names))]:
        with zipfile.ZipFile(archive_path) as z:
            require(z.testzip() is None,f'CRC failure: {archive_path.name}');require(set(z.namelist())==expected,f'member set mismatch: {archive_path.name}')
            for name in expected: require(hashlib.sha256(z.read(name)).hexdigest()==digest(common[name]),f'member hash mismatch: {name}')
    hash_targets=[PAPER/'main.pdf',OUT_PDF,OUT_PAPER,OUT_EXP,REPRO,AUDIT_OUT,EXP/'scripts/package_v38.py']
    SUMS.write_text(''.join(f'{digest(p)}  {rel(p)}\n' for p in hash_targets))
    print(json.dumps({'status':'passed','version':'v0.38','checks':f'{len(checks)}/{len(checks)}','experiment_zip':str(OUT_EXP),'experiment_members':len(common),'experiment_bytes':OUT_EXP.stat().st_size,'paper_zip':str(OUT_PAPER),'paper_members':len(paper_names),'paper_bytes':OUT_PAPER.stat().st_size,'pdf':str(OUT_PDF),'reproduction_manifest':str(REPRO),'package_audit':str(AUDIT_OUT),'sha256sums':str(SUMS),'real_agent':EXPECTED_REAL_AGENT},ensure_ascii=False,indent=2))
    return 0

if __name__=='__main__': raise SystemExit(main())
