#!/usr/bin/env python3
"""Separate disk/ZIP reread for v0.42; does not import package_v42."""
import collections,hashlib,json,zipfile
from pathlib import Path
import pymupdf
ROOT=Path(__file__).resolve().parents[2]; EXP=ROOT/'experiments'; OUT=EXP/'results'
EZ=ROOT/'零配合写时协调_v0.42_实验包.zip'; PZ=ROOT/'CMU工作论文_v0.42_源码图件.zip'
BASE_EXP=ROOT/'零配合写时协调_v0.41_实验包.zip'; BASE_PAPER=ROOT/'CMU工作论文_v0.41_源码图件.zip'
sha_bytes=lambda b:hashlib.sha256(b).hexdigest(); sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
checks=[]
def ck(n,ok,loc): checks.append({'name':n,'passed':bool(ok),'locator':loc})
with zipfile.ZipFile(EZ) as ez, zipfile.ZipFile(PZ) as pz:
    en=ez.namelist(); pn=pz.namelist(); es=set(en); ps=set(pn); prefix='results/protocol_baseline_study/'
    ck('experiment_member_count_unique',len(en)==len(es)==200262,'experiment ZIP')
    ck('paper_member_count_unique',len(pn)==len(ps)==89,'paper ZIP')
    ck('experiment_crc',ez.testzip() is None,'experiment ZIP CRC')
    ck('paper_crc',pz.testzip() is None,'paper ZIP CRC')
    raw=[json.loads(x) for x in ez.read(prefix+'runs.jsonl').decode().splitlines() if x]
    val=json.loads(ez.read(prefix+'validation.json')); aud=json.loads(ez.read(prefix+'audit.json')); ma=json.loads(ez.read(prefix+'MANIFEST_AUDIT.json'))
    ck('raw_and_validation',len(raw)==42 and sha_bytes(ez.read(prefix+'runs.jsonl'))=='9b0b8e3dd41640ebf34e4093ea237f3c24b5519e026defae90072a5d35b48e6d' and val['checks_passed']==val['checks_total']==474,'raw/validation')
    ck('independent_and_manifest',aud['checks_passed']==aud['checks_total']==25 and aud['required_artifact_members_checked']==468 and ma['checks_passed']==ma['checks_total']==15 and ma['members']==956,'audit/manifest')
    ck('fixture_aggregate',sum(r['fixture_clean_integration'] for r in raw)==30 and sum(not r['fixture_clean_integration'] for r in raw)==12 and sum(r['semantic_conflict_escape'] for r in raw)==12 and sum(r['silent_lost_update'] for r in raw)==6 and sum(r['agents']['B']['ignored_lease_rejection'] for r in raw)==6,'42 raw runs')
    ck('real_agent_empty',all(v is None for v in val['real_agent_results'].values()) and val['execution_ready'] is False and all(r['cir'] is None and all(v is None for v in r['real_agent_results'].values()) for r in raw),'validation/raw real-agent fields')
    ck('development_and_regression',b'FileNotFoundError' in ez.read('campaign/logs/protocol-baseline-dev-01.log') and b'keys must be str' in ez.read('campaign/logs/protocol-baseline-dev-02.log') and json.loads(ez.read('results/protocol_baseline_study_dev_03/validation.json'))['checks_passed']==89 and b'Ran 299 tests in 163.105s' in ez.read('campaign/logs/full-suite-50.log'),'development/full-suite-50')
    pdfname='CMU工作论文_v0.42_强Protocol-only基线.pdf'; pdfbytes=pz.read(pdfname); doc=pymupdf.open(stream=pdfbytes,filetype='pdf')
    ck('paper_pdf',sha_bytes(pdfbytes)=='50fc39924563aab3277a513bd9e4ac472ee8a68e74bd21b7855d461dc06d6be0' and doc.page_count==62 and 'cells remain empty until credentialed concurrent execution.' in ' '.join(doc[0].get_text().split()),'versioned PDF')
    pa=json.loads(pz.read('verification/v42_audit.json')); vr=json.loads(pz.read('verification/v42_visual_review.json'))
    ck('paper_acceptance',pa['passed']==pa['total']==52 and vr['passed'] and len(vr['reviewed_pages'])==11 and sha_bytes(pz.read('main.tex'))=='8dccca1d29289c49db9a7a024aaedd3a107258b57c6c8dfd0344c868fe80c862','paper verification/TeX')
    ck('frozen_baselines',sha_bytes(ez.read('results/lease_nonopen_overlap_ttl_alias/runs.jsonl'))=='a6d7d2cb22cb811f09e74ad1a846b0b8ba54656a662647f941a8a38085a3ec8a' and sha_bytes(ez.read('results/lease_nonopen_overlapping_interleavings/runs.jsonl'))=='9b2410df25b1314e02743bfbfb108492b9fc686ac8403ab14c4ad122b7633888','v0.41/v0.40 raw in experiment ZIP')
    repro=json.loads(ez.read('results/v42_REPRODUCTION_MANIFEST.json')); updates=repro['update_members']
    ck('reproduction_baseline',repro['baseline']['experiment_zip_sha256']==sha(BASE_EXP) and repro['baseline']['paper_zip_sha256']==sha(BASE_PAPER) and len({x['path'] for x in updates})==len(updates),'v42 reproduction manifest/v0.41 ZIPs')
    ck('reproduction_members',all(x['path'] in es and sha_bytes(ez.read(x['path']))==x['sha256'] for x in updates),f'{len(updates)} incremental members')
package_audit=json.loads((OUT/'v42_PACKAGE_AUDIT.json').read_text()); ck('package_audit_34',package_audit['status']=='passed' and package_audit['checks_passed']==package_audit['checks_total']==34,'v42_PACKAGE_AUDIT.json')
report={'schema':'v42-independent-package-reread-v1','status':'passed' if all(x['passed'] for x in checks) else 'failed','checks_passed':sum(x['passed'] for x in checks),'checks_total':len(checks),
        'experiment_members':len(en),'paper_members':len(pn),'experiment_zip_sha256':sha(EZ),'paper_zip_sha256':sha(PZ),'checks':checks,'real_agent_execution_ready':False}
out=OUT/'v42_PACKAGE_REREAD.json'; out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'status':report['status'],'checks':f"{report['checks_passed']}/{report['checks_total']}",'experiment_zip_sha256':report['experiment_zip_sha256'],'paper_zip_sha256':report['paper_zip_sha256'],'reread_sha256':sha(out)},ensure_ascii=False,indent=2))
raise SystemExit(0 if report['status']=='passed' else 1)
