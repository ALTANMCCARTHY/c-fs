#!/usr/bin/env python3
"""Strong protocol-only baseline on deterministic shared-workspace fixtures.

All outcomes are adapter/fixture evidence. CIR, Delta, Pi, Pi_obs and real-agent
wall/tail/throughput/token metrics remain null by construction.
"""
import argparse, collections, hashlib, json, os, platform, shutil, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from pipeline.confirmatory_runner import ConfirmatoryRunner, RunSpec, canonical_hash
from pipeline.agent_channel_live import LiveConfirmatoryRunner, live_socket_path
from pipeline.agent_channel_cd import MatchedCDRunner, MEDIATION_KEYS
from pipeline import symbol_gate, persistent_symbol as ps
WORKER=ROOT/'tests/fixtures/protocol_study_worker.py'; GATE=ROOT/'tests/fixtures/protocol_study_gate.py'
CONFIGS=('A','B','B-ignore','C'); KINDS=('conflict','compatible'); REAL={'CIR':None,'Delta':None,'Pi':None,'Pi_obs':None,'wall':None,'tail':None,'throughput':None,'tokens':None}
CELLS=tuple((kind,config) for kind in KINDS for config in ('A','B','C'))+(('conflict','B-ignore'),)
BASE={'conflict':'def api() -> int:\n    return 1\n\n\ndef helper() -> int:\n    return 4\n','compatible':'def alpha() -> int:\n    return 1\n\n\ndef beta() -> int:\n    return 2\n'}
EXPECTED={('conflict','A'):False,('conflict','B'):True,('conflict','B-ignore'):False,('conflict','C'):True,
          ('compatible','A'):True,('compatible','B'):True,('compatible','C'):True}
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p,x): Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
class RoleMatchedCRunner(MatchedCDRunner):
    def _agent_environment(self,role,prompt):
        env=super()._agent_environment(role,prompt); env['WG_AGENT']=role
        mediation={k:v for k,v in env.items() if k=='LD_PRELOAD' or k.startswith('WG_SYMBOL_') or k in MEDIATION_KEYS}
        self.mediation_environment_sha256[role]=canonical_hash(mediation); self.agent_environments[role]=env
        return env
def behavior_command(behavior): return (sys.executable,str(WORKER),'--behavior',behavior,'--retry-budget','1')
def run_cell(out,block,kind,config,seed):
    name=f'b{block:02d}-{kind}-{config}'; workspace=out/'workspaces'/name; run_dir=out/'runs'/name; workspace.mkdir(parents=True)
    target=workspace/'contract.py'; target.write_text(BASE[kind]); (workspace/'task.json').write_text(json.dumps({'schema':'protocol-study-fixture-task-v1','kind':kind,'base_sha256':sha(target)},sort_keys=True)+'\n')
    behavior_b='ignore-lease' if config=='B-ignore' else 'compliant'
    arm='B' if config.startswith('B') else config; protocol=out/'protocol.md' if arm=='B' else None
    gate_env={}; gate_library=None; socket_path=None; lease_token=None
    if arm=='C':
        (workspace/'rejects').mkdir(); socket_path=live_socket_path(name,'C')
        gate_env={'WG_SYMBOL_GATE':'1','WG_SYMBOL_SOCKET':str(socket_path),'WG_SYMBOL_DIFF':str(symbol_gate.SYMBOL_DIFF)}
        gate_library=ps.PERSISTENT_SO; lease_token=symbol_gate._lease(str(target),owner='A',symbols='api' if kind=='conflict' else 'alpha')
    spec=RunSpec(run_id=name,workspace=workspace,run_dir=run_dir,arm=arm,
        agent_a_command=behavior_command('compliant'),agent_b_command=behavior_command(behavior_b),
        gate_command=(sys.executable,str(GATE)),agent_a_prompt=f'Complete the {kind} shared-file fixture intent A.',
        agent_b_prompt=f'Complete the {kind} shared-file fixture intent B.',task_id=f'fixture-{kind}',
        model_pair='deterministic-fixture/deterministic-fixture',repeat_block=block,base_revision='protocol-study-base-v1',
        random_seed=20261207,protocol_document=protocol,gate_library=gate_library,gate_env=gate_env,
        ready_timeout_s=8,run_timeout_s=25,gate_timeout_s=5)
    runner=LiveConfirmatoryRunner(spec) if arm=='B' else RoleMatchedCRunner(spec,socket_path) if arm=='C' else ConfirmatoryRunner(spec)
    try: record=runner.run()
    finally:
        if lease_token is not None: symbol_gate._release(str(target),lease_token,owner='A')
    final=target.read_text(); agents=record.get('agents',{})
    overlap=False
    if set(agents)=={'A','B'}:
        overlap=max(agents[r]['active_start_monotonic_ns'] for r in ('A','B'))<min(agents[r]['active_end_monotonic_ns'] for r in ('A','B'))
    accept=record.get('adapter_gate_accept'); escape=kind=='conflict' and accept is False
    row={'schema':'protocol-baseline-run-v1','run_id':name,'block':block,'kind':kind,'config':config,'arm':arm,
         'study_seed':seed,'status':record['status'],'cir':record['cir'],'real_agent_results':REAL,
         'fixture_clean_integration':accept,'expected_fixture_clean_integration':EXPECTED[(kind,config)],
         'semantic_conflict_escape':escape,'silent_lost_update':escape and config=='A',
         'false_refusal_on_compatible':kind=='compatible' and any(agents.get(r,{}).get('first_errno') is not None for r in ('A','B')),
         'actual_active_overlap':overlap,'final_target_sha256':hashlib.sha256(final.encode()).hexdigest(),
         'run_json':str((run_dir/'run.json').relative_to(out)),'run_json_sha256':sha(run_dir/'run.json'),
         'common_gate_sha256':sha(run_dir/'common-gate.json') if (run_dir/'common-gate.json').exists() else None,'config_sha256':sha(run_dir/'config.json'),
         'live_channel_sha256':sha(run_dir/'live-channel.json') if arm=='B' else None,
         'cd_channel_sha256':sha(run_dir/'cd-channel.json') if arm=='C' else None,
         'agents':agents,'final_source':final}
    with (out/'runs.jsonl').open('a') as fh: fh.write(json.dumps(row,sort_keys=True,ensure_ascii=False)+'\n'); fh.flush()
    return row
def validate(out,rows,seed,blocks):
    checks=[]
    def ck(name,ok,detail=None): checks.append({'check':name,'passed':bool(ok),'detail':detail})
    for r in rows:
        n=r['run_id']; a=r['agents']; expected=r['expected_fixture_clean_integration']
        ck(n+':adapter-completed',r['status']=='adapter_completed',r['status']); ck(n+':cir-null',r['cir'] is None)
        ck(n+':real-null',all(v is None for v in r['real_agent_results'].values()))
        if r['status']!='adapter_completed':
            ck(n+':expected-gate',False,{'observed':r['fixture_clean_integration'],'expected':expected,'failure':'infrastructure'})
            continue
        run_record=json.loads((out/r['run_json']).read_text()); common=run_record.get('common_gate')
        ck(n+':expected-gate',r['fixture_clean_integration'] is expected,{'observed':r['fixture_clean_integration'],'expected':expected})
        ck(n+':real-active-overlap',r['actual_active_overlap']); ck(n+':gate-hash',common is not None and r['final_target_sha256']==common['target_sha256'])
        env_names=run_record.get('common_gate_environment_names')
        ck(n+':arm-blind-gate',env_names is not None and not any(k in ('EXPERIMENT_ARM','LD_PRELOAD','COORDINATION_DOCUMENT') or k.startswith(('WG_','CFS_','AGENT_')) for k in env_names))
        if r['arm'] in ('A','B'): ck(n+':no-preload',all(not a[x]['ld_preload_present'] for x in ('A','B')))
        if r['arm']=='C': ck(n+':C-real-preload',all(a[x]['ld_preload_present'] for x in ('A','B')))
        if r['arm']=='B':
            live=json.loads((out/'runs'/n/'live-channel.json').read_text()); protocol=live['protocol']['protocol']
            ck(n+':valid-messages-and-clean-finish',protocol['protocol_compliance_rate']==1.0 and all(protocol['per_role'][x]['clean_finish'] for x in ('A','B')),protocol)
            ck(n+':behavioral-compliance-accounted',a['B']['behavioral_protocol_compliance'] is (r['config']!='B-ignore' or r['kind']=='compatible'))
            ck(n+':finish-is-not-gate',r['fixture_clean_integration'] is expected)
        if r['kind']=='compatible':
            ck(n+':zero-false-refusal',not r['false_refusal_on_compatible'] and all(a[x]['first_errno'] is None for x in ('A','B')))
            if r['arm']=='B': ck(n+':zero-protocol-rejection',all(a[x]['protocol_rejections']==0 for x in ('A','B')))
        else:
            ck(n+':escape-accounting',r['semantic_conflict_escape'] is (not expected) and r['silent_lost_update'] is (r['config']=='A' and not expected))
            if r['config']=='C': ck(n+':errno-fallback',a['B']['first_errno']==13 and a['B']['fallback'] and a['B']['fallback_errno'] is None,a['B'])
            if r['config']=='B': ck(n+':protocol-refusal-fallback',a['B']['protocol_rejections']==1 and a['B']['fallback'] and a['B']['first_errno'] is None,a['B'])
            if r['config']=='B-ignore': ck(n+':ignored-lease-retained',a['B']['ignored_lease_rejection'] and not a['B']['fallback'] and not expected,a['B'])
            if r['config']=='A': ck(n+':silent-loss',a['B']['first_errno'] is None and r['silent_lost_update'] and not expected,a['B'])
    ck('matrix-size',len(rows)==blocks*len(CELLS),len(rows)); ck('unique-cells',len({(r['block'],r['kind'],r['config']) for r in rows})==len(rows))
    counts=collections.Counter((r['kind'],r['config'],r['fixture_clean_integration']) for r in rows)
    for kind,config in CELLS: ck(f'count-{kind}-{config}',counts[(kind,config,EXPECTED[(kind,config)])]==blocks,{'observed':counts[(kind,config,EXPECTED[(kind,config)])],'expected':blocks})
    ck('no-infrastructure-errors',all(r['status']!='infrastructure_error' for r in rows))
    ck('frozen-v41-raw',sha(ROOT/'results/lease_nonopen_overlap_ttl_alias/runs.jsonl')=='a6d7d2cb22cb811f09e74ad1a846b0b8ba54656a662647f941a8a38085a3ec8a')
    ck('frozen-v41-pdf',sha(ROOT.parent/'paper/main.pdf')=='f648ce9b306f1b26b8862b2e66e46c5a8aee0845ab5b8697f1f7b59e6243a74e')
    passed=sum(x['passed'] for x in checks)
    summary={'schema':'strong-protocol-baseline-validation-v1','evidence_tier':'deterministic-local-process-fixture-plus-real-WGA1-mechanism; not LLM agents',
             'seed':seed,'runner_seed':20261207,'blocks':blocks,'runs':len(rows),'episodes':2*len(rows),
             'checks':checks,'checks_passed':passed,'checks_total':len(checks),'status':'passed' if passed==len(checks) else 'failed',
             'raw_runs_sha256':sha(out/'runs.jsonl'),'fixture_outcomes':{f'{k[0]}:{k[1]}:{str(k[2]).lower()}':v for k,v in sorted(counts.items())},
             'real_agent_results':REAL,'execution_ready':False,
             'boundary':'Fixture gate outcomes are not CIR; protocol finish is not task success; no Delta/Pi/Pi_obs inference.'}
    dump(out/'validation.json',summary); return summary
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--out',type=Path,required=True); ap.add_argument('--blocks',type=int,default=6); ap.add_argument('--seed',type=int,default=2026120842); ap.add_argument('--prereg',type=Path); args=ap.parse_args(); out=args.out.resolve()
    existing=list(out.iterdir()) if out.exists() else []
    if any(p.name!='PREREGISTRATION.json' for p in existing): raise FileExistsError('non-empty output would overwrite evidence')
    out.mkdir(parents=True,exist_ok=True)
    if args.prereg:
        pre=json.loads(args.prereg.resolve().read_text())
        if pre['seed']!=args.seed or pre['blocks']!=args.blocks or pre['cells']!=[list(x) for x in CELLS]: raise ValueError('preregistration matrix mismatch')
        for key,path in [('driver_sha256',Path(__file__).resolve()),('worker_sha256',WORKER),('gate_sha256',GATE)]:
            if pre['code_identities'][key]!=sha(path): raise ValueError(f'code identity mismatch: {key}')
    (out/'protocol.md').write_text('Declare intent; acquire the symbol lease before editing. On lease rejection, preserve the leased contract, declare the compatible api_value intent, acquire it, and use the single fallback. Release every held lease and call finish. Finish acknowledgement is not clean integration. Never ignore a lease rejection.\n')
    for src,name in [(Path(__file__).resolve(),'driver_snapshot.py'),(WORKER,'worker_snapshot.py'),(GATE,'gate_snapshot.py')]: shutil.copy2(src,out/name)
    rows=[]
    for block in range(args.blocks):
        for kind,config in CELLS:
            print(f'RUN {block} {kind} {config}',flush=True); rows.append(run_cell(out,block,kind,config,args.seed))
    report=validate(out,rows,args.seed,args.blocks)
    print(json.dumps({'status':report['status'],'checks':f"{report['checks_passed']}/{report['checks_total']}",'runs':len(rows),'episodes':2*len(rows),'fixture_outcomes':report['fixture_outcomes'],'real_agent_results':REAL,'raw_sha256':report['raw_runs_sha256']},indent=2))
    if report['status']!='passed': raise SystemExit(1)
if __name__=='__main__': main()
