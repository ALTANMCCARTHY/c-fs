#!/usr/bin/env python3
"""Independent disk audit for the strong protocol-only fixture study."""
import argparse, collections, hashlib, json, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def rows(p): return [json.loads(x) for x in pathlib.Path(p).read_text().splitlines() if x]
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--out',type=pathlib.Path,default=ROOT/'results/protocol_baseline_study'); args=ap.parse_args(); out=args.out.resolve()
    raw=rows(out/'runs.jsonl'); val=json.loads((out/'validation.json').read_text()); pre=json.loads((out/'PREREGISTRATION.json').read_text()); checks=[]
    def ck(n,ok,obs=None): checks.append({'check':n,'passed':bool(ok),'observed':obs})
    ck('raw-count',len(raw)==pre['planned_runs']==42,len(raw)); ck('unique-cells',len({(r['block'],r['kind'],r['config']) for r in raw})==42)
    ck('raw-hash',val['raw_runs_sha256']==sha(out/'runs.jsonl'),sha(out/'runs.jsonl'))
    ck('snapshot-identities',all(sha(out/name)==pre['code_identities'][key] for name,key in [('driver_snapshot.py','driver_sha256'),('worker_snapshot.py','worker_sha256'),('gate_snapshot.py','gate_sha256')]))
    ck('source-identities',all(sha(path)==pre['code_identities'][key] for path,key in [(ROOT/'pipeline/protocol_baseline_study.py','driver_sha256'),(ROOT/'tests/fixtures/protocol_study_worker.py','worker_sha256'),(ROOT/'tests/fixtures/protocol_study_gate.py','gate_sha256')]))
    run_records={r['run_id']:json.loads((out/r['run_json']).read_text()) for r in raw}
    ck('status-and-cir',all(r['status']=='adapter_completed' and r['cir'] is None and run_records[r['run_id']]['cir'] is None for r in raw))
    ck('real-agent-null',all(all(v is None for v in r['real_agent_results'].values()) for r in raw) and all(v is None for v in val['real_agent_results'].values()) and val['execution_ready'] is False)
    ck('run-artifact-hashes',all(sha(out/r['run_json'])==r['run_json_sha256'] and sha(out/'runs'/r['run_id']/'config.json')==r['config_sha256'] and sha(out/'runs'/r['run_id']/'common-gate.json')==r['common_gate_sha256'] for r in raw))
    final_ok=[]
    for r in raw:
        target=out/'workspaces'/r['run_id']/'contract.py'; text=target.read_text(); gate=run_records[r['run_id']]['common_gate']
        final_ok.append(text==r['final_source'] and hashlib.sha256(text.encode()).hexdigest()==r['final_target_sha256']==gate['target_sha256'])
    ck('final-source-and-gate-hashes',all(final_ok),sum(final_ok))
    ck('gate-outcomes',all(r['fixture_clean_integration'] is r['expected_fixture_clean_integration'] and r['fixture_clean_integration']==all(run_records[r['run_id']]['common_gate'][k] for k in ('compile_pass','tests_pass','contract_pass')) for r in raw))
    ck('independent-overlap',all(max(r['agents'][x]['active_start_monotonic_ns'] for x in ('A','B'))<min(r['agents'][x]['active_end_monotonic_ns'] for x in ('A','B')) and r['actual_active_overlap'] for r in raw))
    ck('arm-blind-gate',all(not any(k in ('EXPERIMENT_ARM','LD_PRELOAD','COORDINATION_DOCUMENT') or k.startswith(('WG_','CFS_','AGENT_')) for k in run_records[r['run_id']]['common_gate_environment_names']) for r in raw))
    ck('A-B-have-no-preload',all(not r['agents'][x]['ld_preload_present'] for r in raw if r['arm'] in ('A','B') for x in ('A','B')))
    b=[r for r in raw if r['arm']=='B']; lives={r['run_id']:json.loads((out/'runs'/r['run_id']/'live-channel.json').read_text()) for r in b}
    ck('B-peer-bound-protocol',all(lives[r['run_id']]['protocol']['transport']=='unix-stream-peer-credentials-v1' and lives[r['run_id']]['protocol']['peer_violations']==0 and not lives[r['run_id']]['channel_errors'] for r in b))
    ck('B-message-validity-and-clean-finish',all(lives[r['run_id']]['protocol']['protocol']['protocol_compliance_rate']==1.0 and all(lives[r['run_id']]['protocol']['protocol']['per_role'][x]['clean_finish'] for x in ('A','B')) for r in b))
    ck('B-finish-is-not-task-success',sum(not r['fixture_clean_integration'] for r in b)==6 and all(lives[r['run_id']]['protocol']['protocol']['per_role']['B']['clean_finish'] for r in b))
    compliant=[r for r in b if r['kind']=='conflict' and r['config']=='B']; ignored=[r for r in b if r['config']=='B-ignore']
    ck('B-compliant-refusal-fallback',len(compliant)==6 and all(r['agents']['B']['protocol_rejections']==1 and r['agents']['B']['fallback'] and r['agents']['B']['behavioral_protocol_compliance'] and r['fixture_clean_integration'] for r in compliant))
    ck('B-ignore-retained',len(ignored)==6 and all(r['agents']['B']['ignored_lease_rejection'] and not r['agents']['B']['behavioral_protocol_compliance'] and not r['agents']['B']['fallback'] and not r['fixture_clean_integration'] and r['semantic_conflict_escape'] and not r['silent_lost_update'] for r in ignored))
    c=[r for r in raw if r['arm']=='C']; cds={r['run_id']:json.loads((out/'runs'/r['run_id']/'cd-channel.json').read_text()) for r in c}
    ck('C-real-WGA1',len(c)==12 and all(r['agents'][x]['ld_preload_present'] for r in c for x in ('A','B')) and all(cds[r['run_id']]['mechanism_server']['ready']['audit_mode']=='wga1-preopened-oappend-oswrite-v1' and not cds[r['run_id']]['channel_errors'] for r in c))
    cc=[r for r in c if r['kind']=='conflict']
    ck('C-errno-fallback',len(cc)==6 and all(r['agents']['B']['first_errno']==13 and r['agents']['B']['fallback'] and r['agents']['B']['fallback_errno'] is None and r['fixture_clean_integration'] for r in cc))
    compatible=[r for r in raw if r['kind']=='compatible']
    ck('compatible-zero-false-refusal',len(compatible)==18 and all(r['fixture_clean_integration'] and not r['false_refusal_on_compatible'] and all(r['agents'][x]['first_errno'] is None for x in ('A','B')) for r in compatible))
    aconf=[r for r in raw if r['config']=='A' and r['kind']=='conflict']
    ck('A-silent-lost-update',len(aconf)==6 and all(r['silent_lost_update'] and r['semantic_conflict_escape'] and not r['fixture_clean_integration'] and r['agents']['B']['first_errno'] is None for r in aconf))
    counts={'pass':sum(r['fixture_clean_integration'] for r in raw),'fail':sum(not r['fixture_clean_integration'] for r in raw),'escape':sum(r['semantic_conflict_escape'] for r in raw),'silent':sum(r['silent_lost_update'] for r in raw),'ignored':sum(r['agents']['B']['ignored_lease_rejection'] for r in ignored)}
    ck('aggregate-preregistration',counts=={'pass':30,'fail':12,'escape':12,'silent':6,'ignored':6},counts)
    required=['config.json','events.jsonl','run.json','common-gate.json','agent-A.stdout','agent-A.stderr','agent-B.stdout','agent-B.stderr','common-gate.stdout','common-gate.stderr']
    missing=[]; members=0
    for r in raw:
        rd=out/'runs'/r['run_id']; extras=['live-channel.json','protocol-transcript.jsonl'] if r['arm']=='B' else ['cd-channel.json'] if r['arm']=='C' else []
        for name in required+extras:
            members+=1
            if not (rd/name).is_file(): missing.append(f'{r["run_id"]}/{name}')
    ck('required-artifacts',not missing,{'members':members,'missing':missing})
    ck('frozen-v0.41',sha(ROOT/'results/lease_nonopen_overlap_ttl_alias/runs.jsonl')=='a6d7d2cb22cb811f09e74ad1a846b0b8ba54656a662647f941a8a38085a3ec8a' and sha(ROOT.parent/'paper/main.pdf')=='f648ce9b306f1b26b8862b2e66e46c5a8aee0845ab5b8697f1f7b59e6243a74e')
    passed=sum(x['passed'] for x in checks); report={'schema':'strong-protocol-baseline-independent-audit-v1','status':'passed' if passed==len(checks) else 'failed','checks':checks,'checks_passed':passed,'checks_total':len(checks),'records':len(raw),'episodes':2*len(raw),'required_artifact_members_checked':members,'raw_runs_sha256':sha(out/'runs.jsonl'),'aggregate':counts,'real_agent_results':val['real_agent_results'],'execution_ready':False}
    (out/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,sort_keys=True)+'\n'); print(json.dumps({'status':report['status'],'checks':f'{passed}/{len(checks)}','records':len(raw),'episodes':2*len(raw),'artifact_members':members,'aggregate':counts},indent=2))
    if passed!=len(checks):
        for x in checks:
            if not x['passed']: print(json.dumps(x),file=sys.stderr)
        raise SystemExit(1)
if __name__=='__main__': main()
