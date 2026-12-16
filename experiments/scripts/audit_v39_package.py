#!/usr/bin/env python3
"""Audit the actual v0.39 ZIP members, not only source directories."""
import hashlib, json, zipfile
from pathlib import Path, PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
MAIN=ROOT.parent
FORMAL=ROOT/'results/lease_nonopen_multiwriter_ablation'
EXP=MAIN/'零配合写时协调_v0.39_实验包.zip'
PAPER=MAIN/'CMU工作论文_v0.39_源码图件.zip'
OUT=ROOT/'results/v39_PACKAGE_AUDIT.json'
sha_bytes=lambda b:hashlib.sha256(b).hexdigest()
sha_file=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null=lambda d:all(v is None for k,v in d.items() if k!='execution_ready') and d.get('execution_ready') is False
FORMAL_PREFIX='results/lease_nonopen_multiwriter_ablation/'
PDF_NAME='CMU工作论文_v0.39_多写者调度泛化.pdf'


def main():
    with zipfile.ZipFile(EXP) as ez, zipfile.ZipFile(PAPER) as pz:
        en,pn=ez.namelist(),pz.namelist()
        safe=lambda names:all(not PurePosixPath(n).is_absolute() and '..' not in PurePosixPath(n).parts for n in names)
        manifest=[json.loads(x) for x in ez.read(FORMAL_PREFIX+'ARTIFACT_MANIFEST.jsonl').decode().splitlines() if x]
        complete=all(r['path'] in en and sha_bytes(ez.read(r['path']))==r['sha256'] for r in manifest)
        sem=json.loads(ez.read(FORMAL_PREFIX+'MANIFEST_AUDIT.json'))
        repro=json.loads(ez.read('results/v39_REPRODUCTION_MANIFEST.json'))
        paper_audit=json.loads(pz.read('verification/v39_audit.json'))
        visual=json.loads(pz.read('verification/v39_visual_review.json'))
        formal_v=json.loads(ez.read(FORMAL_PREFIX+'validation.json'))
        dev1=sha_bytes(ez.read('results/lease_nonopen_multiwriter_ablation_dev_01/runs.jsonl'))
        dev2=sha_bytes(ez.read('results/lease_nonopen_multiwriter_ablation_dev_02/runs.jsonl'))
        checks=[
          ('experiment_crc',ez.testzip() is None),
          ('paper_crc',pz.testzip() is None),
          ('safe_paths',safe(en) and safe(pn)),
          ('experiment_unique_members',len(en)==len(set(en))),
          ('paper_unique_members',len(pn)==len(set(pn))),
          ('all_17527_manifest_members_and_hashes',len(manifest)==17527 and complete),
          ('formal_raw',sha_bytes(ez.read(FORMAL_PREFIX+'runs.jsonl'))=='411691dafc1baf7460901b8e7e81827df72f517e4e72394461e9703aa2ed20e2'),
          ('formal_validation',sha_bytes(ez.read(FORMAL_PREFIX+'validation.json'))=='db665369777be777ccdb25101355ab7feea0bd9f281fa205313f010edf726558'),
          ('formal_audit',sha_bytes(ez.read(FORMAL_PREFIX+'audit.json'))=='a5ee7be0edd1ef3fa2e0b53b4c13cf065be3e0a96645d6623c6e429047d485bf'),
          ('policy_analysis',sha_bytes(ez.read(FORMAL_PREFIX+'POLICY_ANALYSIS.json'))=='d08f725f33d0de67c0e8147cde06c89d644686239bdd7e74427db74de901bce4'),
          ('preregistration',sha_bytes(ez.read(FORMAL_PREFIX+'PREREGISTRATION.json'))=='7447700017538dde72b201bcb41062d5ba49882219beca3b9dee7cc514c8550a'),
          ('manifest_semantic_16',sem['passed'] and len(sem['checks'])==16 and all(x['pass'] for x in sem['checks'])),
          ('full_suite_263',sha_bytes(ez.read('campaign/logs/full-suite-46.log'))=='bcc4f75d3eab99064c42267f8d8963d7d9d6364165cbcb65787e6e6be9dc1ffc'),
          ('failed_harness_preserved',sha_bytes(ez.read('campaign/logs/full-suite-45.log'))=='f03b516fe5236f69d5a002230dfc306f9df8659fdfcacd4c023a37a00e70ddf7'),
          ('development_raws_separate',dev1=='cbf6aa85e8c8d8b24a9b2186cd763751fd4b47aa885500d816032f8aad13ddce' and dev2=='9fdcd26ac4909fff2433408ded31cdf76df9bb1984117628e7bea16d16c16023'),
          ('code_and_snapshots',sha_bytes(ez.read('pipeline/lease_nonopen_multiwriter_ablation.py'))==sha_bytes(ez.read(FORMAL_PREFIX+'driver_snapshot.py'))=='16781282cbedf4e25c39930e086c0328ad140d176380e42d098f1f9eec91bbe6' and sha_bytes(ez.read('pipeline/lease_nonopen_multiwriter_ablation_audit.py'))==sha_bytes(ez.read(FORMAL_PREFIX+'audit_snapshot.py'))=='fc3dc1235a382094b6c926d4935af28ddcd3efedffdc71c418754aeacb4a658b' and sha_bytes(ez.read('pipeline/lease_nonopen_multiwriter_policy_analysis.py'))=='657f155dc584052d956909bde981926ece31768c29c4666e21564765e1b60341'),
          ('paper_pdf_hash',sha_bytes(pz.read(PDF_NAME))=='4ee66b123e5e1980b2349865b810bef6d88d520b5c05e92c24654826c285cba9'),
          ('paper_tex_hash',sha_bytes(pz.read('main.tex'))=='d794d7179d2302df696d42ff6ff2d4d1d53ffae3df96b812b235b82e8e029a59'),
          ('paper_audit_41',paper_audit['passed']==paper_audit['total']==41 and paper_audit['pdf_sha256']=='4ee66b123e5e1980b2349865b810bef6d88d520b5c05e92c24654826c285cba9'),
          ('visual_review_10_pages',visual['status']=='passed' and len(visual['pages_reviewed'])==10 and visual['pdf_sha256']==paper_audit['pdf_sha256']),
          ('reproduction_real_agent_null',agent_null(repro['real_agent'])),
          ('v38_raw_unchanged',sha_file(ROOT/'results/lease_nonopen_occ_ttl_ablation/runs.jsonl')=='50971dcd593d2e100c4e162f12fa54c07e12813ed77d4fc950aff66f51e499f5'),
          ('v38_packages_unchanged',sha_file(MAIN/'零配合写时协调_v0.38_实验包.zip')=='ca8e548d7418f9dd13911d93e3eb6702961e85f28f61d0956e20baecc0ac7030' and sha_file(MAIN/'CMU工作论文_v0.38_源码图件.zip')=='df124d0d82a566544d65c5a547bd538e66d456e332c8292537fbe4d21f6eb14c'),
          ('formal_real_agent_null',agent_null(formal_v['real_agent'])),
        ]
        report={'schema':'cmu-cfs-v39-package-audit','status':'passed' if all(x for _,x in checks) else 'failed','checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks],'experiment_package':{'path':str(EXP),'members':len(en),'bytes':EXP.stat().st_size,'sha256':sha_file(EXP)},'paper_package':{'path':str(PAPER),'members':len(pn),'bytes':PAPER.stat().st_size,'sha256':sha_file(PAPER)},'real_agent_evidence':False}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False,indent=2));raise SystemExit(0 if report['status']=='passed' else 1)

if __name__=='__main__':main()
