#!/usr/bin/env python3
"""Build a complete regular-file manifest for the v0.34 propagation directory."""
import hashlib, json, os, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FORMAL=ROOT/'results/lease_crossowner_propagation'
VAL,AUDIT,RAW=FORMAL/'validation.json',FORMAL/'audit.json',FORMAL/'runs.jsonl'
MAN,AUD=FORMAL/'ARTIFACT_MANIFEST.jsonl',FORMAL/'MANIFEST_AUDIT.json'
VERSION=34
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()

def semantic(v,a):
    dev01=json.loads((ROOT/'results/lease_crossowner_propagation_dev_01/validation.json').read_text())
    dev02=json.loads((ROOT/'results/lease_crossowner_propagation_dev_02/validation.json').read_text())
    dev02a=json.loads((ROOT/'results/lease_crossowner_propagation_dev_02/audit.json').read_text())
    fig=json.loads((ROOT.parent/'paper/figures/fig21_full_propagation.data.json').read_text())
    checks=[
      ('status',v['status']=='passed' and a['status']=='passed'),
      ('formal_counts',v['checks_passed']==v['checks_total']==1049 and a['checks_passed']==a['checks_total']==34),
      ('raw_612',v['raw_runs']==612 and sum(1 for _ in RAW.open())==612),
      ('raw_hash',v['raw_runs_sha256']==sha(RAW)=='3a04ab6095302ff446f51ecde16a77410ae22201341d34314899e388e61ec565'),
      ('candidate_split',v['candidate_main']=={'correct_admission':54,'true_refusal':18,'overflow_refusal':120,'path_refusal':18,'rows':210,'infrastructure_errors':0}),
      ('original_unmodified',all(sha(Path(x['path']))==x['sha256'] for x in v['metadata']['original_hashes'].values())),
      ('unpromoted_six',len(v['candidate_builds'])==6 and all(m['build_returncode']==0 and not m['promoted'] and m['original_nonlease_sha256']==m['candidate_nonlease_sha256'] for m in v['candidate_builds'])),
      ('variants_pass',len(v['semantic'])==6 and all(m['all_checks'] and m['concurrent_all_checks'] and m['concurrent_writers']==24 and sha(Path(m['validation_path']))==m['validation_sha256'] for m in v['semantic'].values())),
      ('development_separate',dev01['checks_passed']==346 and dev01['checks_total']==377 and dev02['checks_passed']==dev02['checks_total']==377 and dev02a['checks_passed']==dev02a['checks_total']==34),
      ('figure_sources',fig['source_sha256']=={'validation':sha(VAL),'audit':sha(AUDIT),'raw':sha(RAW)}),
      ('real_agent_null',all(x is None for x in v['real_agent_results'].values()) and all(x is None for x in a['real_agent_results'].values())),
    ]
    return {'schema':'propagation-manifest-semantic-v1','version':f'0.{VERSION}','passed':all(ok for _,ok in checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}

def main():
    v=json.loads(VAL.read_text());a=json.loads(AUDIT.read_text())
    out=[]
    with MAN.open('w',encoding='utf-8') as f:
        for base,dirs,files in os.walk(FORMAL):
            dirs.sort()
            for name in sorted(files):
                p=Path(base)/name
                if p in {MAN,AUD} or not p.is_file() or p.is_symlink():continue
                st=p.stat()
                f.write(json.dumps({'path':p.relative_to(ROOT).as_posix(),'bytes':st.st_size,'sha256':sha(p),'evidence_tier':'mechanism_real_writer_and_isolated_candidate'},sort_keys=True)+'\n')
    with AUD.open('w',encoding='utf-8') as f:
        json.dump(semantic(v,a),f,indent=2);f.write('\n')
    print(json.dumps({'members':len(out) if out else sum(1 for _ in MAN.open()),'manifest_sha256':sha(MAN),'audit_sha256':sha(AUD),'semantic':json.loads(AUD.read_text())['passed']},indent=2))
if __name__=='__main__':
    if not VAL.is_file() or not AUDIT.is_file():sys.exit('missing propagation evidence')
    main()
