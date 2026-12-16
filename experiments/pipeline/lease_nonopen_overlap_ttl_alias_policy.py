#!/usr/bin/env python3
"""Normal-policy annotation for v0.41; annotations are not additional executions."""
import argparse, collections, hashlib, json
from pathlib import Path

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--result',required=True); args=ap.parse_args()
    root=Path(args.result).resolve(); records=[json.loads(x) for x in (root/'runs.jsonl').read_text().splitlines() if x]
    prereg=json.loads((root/'PREREGISTRATION.json').read_text()); validation=json.loads((root/'validation.json').read_text())
    reference={(r['family'],r['operation'],r['alias_mode'],r['ttl_phase']):r for r in records if r['arm']=='control_conflict'}
    annotations=[]
    for r in records:
        if r['arm']!='no_ast': continue
        ref=reference[(r['family'],r['operation'],r['alias_mode'],r['ttl_phase'])]
        ref_refusal=any(a['outcome']=='true_refusal' and a['phase']=='retry' for a in ref['attempts'])
        commit=any(a['phase']=='retry' and a['role']=='B' and a['outcome']=='correct_admission' for a in r['attempts'])
        legally_expired=r['ttl_phase']=='late'
        missed=ref_refusal and commit and not legally_expired
        annotations.append({'run_id':r['run_id'],'matched_control_run_id':ref['run_id'],'ttl_phase':r['ttl_phase'],
                            'normal_policy_would_refuse':ref_refusal,'no_ast_committed':commit,
                            'late_expired_lease_admission':legally_expired,'missed_AST_refusal':missed})
    checks=[]
    def check(name,ok,obs,exp): checks.append({'name':name,'passed':bool(ok),'observed':obs,'expected':exp})
    missed=sum(x['missed_AST_refusal'] for x in annotations)
    late=sum(x['late_expired_lease_admission'] for x in annotations)
    check('matched_pairs',len(annotations)==24,len(annotations),24)
    check('missed_AST_refusal',missed==prereg['expected_normal_policy_analysis']['missed_AST_refusal'],missed,prereg['expected_normal_policy_analysis']['missed_AST_refusal'])
    check('late_expired_excluded',late==8 and not any(x['missed_AST_refusal'] for x in annotations if x['ttl_phase']=='late'),late,8)
    check('no_ast_commit',all(x['no_ast_committed'] for x in annotations),'all no-AST final retries',True)
    check('physical',validation['physical_outcomes']==prereg['expected_physical_outcomes'],validation['physical_outcomes'],prereg['expected_physical_outcomes'])
    check('no_unexpected_errors',all(not r['infrastructure_error'] for r in records),'infrastructure errors',0)
    check('real_agent_null',all(v is None for k,v in validation['real_agent'].items() if k!='execution_ready') and not validation['real_agent']['execution_ready'],validation['real_agent'],'all null/false')
    out={'schema':'lease-nonopen-overlap-ttl-alias-policy-analysis-v1','status':'passed' if all(c['passed'] for c in checks) else 'failed',
         'analysis_only':True,'additional_executions':0,'matched_schedule_annotations':annotations,
         'totals':{'no_ast_records':len(annotations),'normal_policy_missed_AST_refusal':missed,'late_expired_lease_admissions_excluded':late,
                   'writer_attempts':sum(r['writer_attempts'] for r in records)},
         'physical_outcomes':dict(collections.Counter(a['outcome'] for r in records for a in r['attempts'])),
         'interpretation_limit':'Matched normal-policy annotations only; late expiry is a legal unleased admission, not a missed AST refusal. No new attempts or real Agent evidence.',
         'checks':checks,'checks_passed':sum(c['passed'] for c in checks),'checks_total':len(checks),
         'raw_runs_sha256':sha(root/'runs.jsonl'),'validation_sha256':sha(root/'validation.json'),
         'real_agent':validation['real_agent'],'promoted':False}
    (root/'POLICY_ANALYSIS.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'status':out['status'],'checks':f"{out['checks_passed']}/{out['checks_total']}",'totals':out['totals'],
                      'policy_sha256':sha(root/'POLICY_ANALYSIS.json')},ensure_ascii=False,indent=2))
    return 0 if out['status']=='passed' else 1
if __name__=='__main__': raise SystemExit(main())
