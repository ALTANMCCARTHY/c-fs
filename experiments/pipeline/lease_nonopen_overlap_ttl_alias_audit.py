#!/usr/bin/env python3
"""Independent v0.41 disk audit; never imports the experiment driver."""
import argparse
import collections
import hashlib
import json
import os
from pathlib import Path


def sha_bytes(x): return hashlib.sha256(x).hexdigest()
def sha(p): return sha_bytes(Path(p).read_bytes())
def rows(p):
    out=[]
    for line in Path(p).read_text(encoding='utf-8').splitlines():
        if line.strip():
            try: out.append(json.loads(line))
            except json.JSONDecodeError as e: out.append({'parse_error': str(e)})
    return out

def check(checks,name,passed,observed,expected):
    checks.append({'name':name,'passed':bool(passed),'observed':observed,'expected':expected})

def independent_record(r):
    w=Path(r['work']); ctl=w/'control'; failures=[]; local={}
    current=(w/'base.py').read_bytes(); opened={}; expected_attempts=[]; traces=collections.Counter()
    expected_stage={}; open_checks=[]; payload_checks=[]; chunk_checks=[]; stage_checks=[]
    roles=list('ABC'[:r['n_writers']]); conflict='B'
    for event in r['schedule_events']:
        for action in event['actions']:
            kind=action['kind']; role=action['role']; phase=action.get('phase','initial'); key=f'{role}:{phase}'
            if kind=='open':
                bpath=ctl/f'base-{role}-{phase}.py'; ppath=ctl/f'payload-{role}-{phase}.py'
                base_bytes=bpath.read_bytes(); payload=ppath.read_bytes()
                latest=current.decode(); marker='' if phase=='initial' else '\n# '+role+': retry\n'
                conflict_payload=(role==conflict and phase=='retry' and r['arm'] in ('control_conflict','no_ast'))
                if phase=='initial': expected_payload=latest+f'\ndef initial_{role}(x):\n    return x + 1\n'
                else: expected_payload=latest+f'\ndef retry_{role}(x):\n    return x + 2\n'
                if conflict_payload: expected_payload=expected_payload.replace('def _helper(x):', 'def _helper(x, y):')
                opened[key]=base_bytes
                open_checks.append(base_bytes==current)
                payload_checks.append(payload.decode()==expected_payload)
            elif kind=='close':
                base_bytes=opened[key]; payload=(ctl/f'payload-{role}-{phase}.py').read_bytes()
                stale=base_bytes!=current
                denied=(r['arm']=='control_conflict' and r['ttl_phase'] in ('early','pending') and
                        role==conflict and phase=='retry')
                if stale: outcome,errno='stale_occ_backpressure',11
                elif denied: outcome,errno='true_refusal',13
                else: outcome,errno='correct_admission',None
                if outcome=='correct_admission':
                    current=payload
                if r['arm']!='no_ast' and outcome!='stale_occ_backpressure' and not (r['ttl_phase']=='late' and role==conflict and phase=='retry'):
                    traces[(sha_bytes(base_bytes),sha_bytes(payload))]+=1
                expected_attempts.append({'role':role,'phase':phase,'outcome':outcome,'errno':errno,
                                          'payload_sha256':sha_bytes(payload)})
                expected_stage[len(expected_attempts)-1]=current
            elif kind=='write':
                a=(w/f'writer-{role}-report.json')
                report=json.loads(a.read_text())['attempts'][phase]
                chunks=report.get('chunks',[])
                chunk_checks.append(len(chunks)==2 and all(c['requested']==c['reported'] for c in chunks))
    final_expected=current
    for i,e in enumerate(expected_attempts):
        report=json.loads((w/f"writer-{e['role']}-report.json").read_text())['attempts'][e['phase']]
        stage=ctl/f"stage-{i:02d}-{e['role']}-{e['phase']}.py"
        stage_checks.append(stage.exists() and stage.read_bytes()==expected_stage[i] and report['close_errno']==e['errno'])
    observed_attempts=[{'role':a['role'],'phase':a['phase'],'outcome':a['outcome'],
                        'errno':a['report']['close_errno'],'payload_sha256':a['payload_sha256']} for a in r['attempts']]
    local['attempts']=observed_attempts==expected_attempts
    local['open_payload_chunks']=all(open_checks+payload_checks+chunk_checks)
    local['stages_final']=all(stage_checks) and (w/'final-target.py').read_bytes()==final_expected
    observed_traces=collections.Counter()
    for role in roles:
        tp=w/f'trace-{role}.jsonl'
        for t in rows(tp) if tp.exists() else []:
            if not t.get('parse_error'): observed_traces[(t['old_sha256'],t['new_sha256'])]+=1
    local['traces']=observed_traces==traces
    expected_rejects=collections.Counter((('EAGAIN' if e['errno']==11 else 'EACCES'), 'close-stale-base' if e['errno']==11 else 'close-symbol') for e in expected_attempts if e['errno'])
    observed_rejects=collections.Counter()
    reject_parse=[]
    for p in sorted(w.glob('rejects-*/*.json')):
        for x in rows(p):
            if x.get('parse_error'): reject_parse.append(str(p))
            else: observed_rejects[(x.get('errno'),x.get('syscall'))]+=1
    local['rejects']=observed_rejects==expected_rejects and not reject_parse
    aliases=[]
    for role in roles:
        p=Path(r['write_target_path']+f'.{role}.symlink')
        if r['alias_mode']=='symlink': aliases.append(p.is_symlink() and p.exists() and os.path.samefile(p,r['write_target_path']))
        else: aliases.append(not p.is_symlink())
    local['alias']=all(aliases)
    report=json.loads((w/f'writer-{conflict}-report.json').read_text())
    a=report['attempts']['retry']; waits=report.get('ttl_waits',[]); exp=r['expires']
    if r['ttl_phase']=='early': ttl=not waits and a['close_started_epoch']<exp
    elif r['ttl_phase']=='pending':
        ttl=(len(waits)==1 and waits[0]['started_epoch']<exp<=waits[0]['finished_epoch'] and
             a['open_epoch']<exp and all(c['finished_epoch']<exp for c in a['chunks']) and a['close_started_epoch']>=exp)
    else: ttl=len(waits)==1 and waits[0]['finished_epoch']>=exp and a['open_epoch']>=exp
    local['ttl']=ttl
    local['parallel_partial']=bool(r['parallel_dispatches']) and bool(r['required_partial_windows'])
    local['process_lease']=all(v==0 for v in r['process_returncodes'].values()) and not r['infrastructure_error'] and r['lease_table_unchanged'] and not r['residual_gate_files']
    artifact_ok=True; members=0
    for a in r['artifacts']:
        p=Path(a['path']); members+=1
        if not p.exists() or p.stat().st_size!=a['bytes'] or sha(p)!=a['sha256']: artifact_ok=False
    local['artifacts']=artifact_ok and members>0
    local['record_flag']=r['ablation_ok'] and r['outcome_ok']
    failures=[k for k,v in local.items() if not v]
    return {'run_id':r['run_id'],'passed':not failures,'failed_checks':failures,
            'attempts':len(expected_attempts),'artifact_members':members,'local_checks':local,
            'trace_expected':[list(x) for x in sorted(traces)] if not local['traces'] else [],
            'trace_observed':[list(x) for x in sorted(observed_traces)] if not local['traces'] else []}


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--result',required=True); ap.add_argument('--out'); args=ap.parse_args()
    result=Path(args.result).resolve(); out=Path(args.out).resolve() if args.out else result/'audit.json'
    prereg=json.loads((result/'PREREGISTRATION.json').read_text())
    validation=json.loads((result/'validation.json').read_text())
    records=rows(result/'runs.jsonl'); checks=[]; details=[]
    for r in records: details.append(independent_record(r))
    records_part=collections.Counter(); attempts_part=collections.Counter()
    for r in records:
        for key in (r['arm'],f"n{r['n_writers']}",r['family'],r['operation'],r['alias_mode'],r['ttl_phase'],'total'): records_part[key]+=1
        for a in r['attempts']:
            for key in (r['arm'],f"n{r['n_writers']}",r['family'],r['operation'],r['alias_mode'],r['ttl_phase'],'total'): attempts_part[key]+=1
    physical=collections.Counter(a['outcome'] for r in records for a in r['attempts'])
    missed=sum(1 for r in records if r['arm']=='no_ast' and r['ttl_phase'] in ('early','pending'))
    check(checks,'independent.every_record',all(x['passed'] for x in details),[x for x in details if not x['passed']],[])
    check(checks,'raw.count',len(records)==prereg['expected_records']['total'],len(records),prereg['expected_records']['total'])
    check(checks,'partition.records',dict(records_part)==prereg['expected_records'],dict(records_part),prereg['expected_records'])
    check(checks,'partition.attempts',dict(attempts_part)==prereg['expected_writer_attempts'],dict(attempts_part),prereg['expected_writer_attempts'])
    check(checks,'partition.physical',dict(physical)==prereg['expected_physical_outcomes'],dict(physical),prereg['expected_physical_outcomes'])
    check(checks,'normal_policy.no_ast_missed_refusals',missed==prereg['expected_normal_policy_analysis'].get('missed_AST_refusal'),missed,prereg['expected_normal_policy_analysis'].get('missed_AST_refusal'))
    check(checks,'raw.hash_matches_validation',sha(result/'runs.jsonl')==validation['raw_runs_sha256'],sha(result/'runs.jsonl'),validation['raw_runs_sha256'])
    check(checks,'validation.status',validation['status']=='passed' and validation['checks_passed']==validation['checks_total'],f"{validation['checks_passed']}/{validation['checks_total']}",'all passed')
    check(checks,'aliases',all(r['alias_semantics_ok'] for r in records),'all records',True)
    check(checks,'ttl',all(r['ttl_timing_ok'] for r in records),'all records',True)
    check(checks,'pending_cross_expiry',sum(r['ttl_phase']=='pending' and r['ttl_timing_ok'] for r in records)==sum(r['ttl_phase']=='pending' for r in records),'all pending',True)
    check(checks,'late_open',sum(r['ttl_phase']=='late' and r['ttl_timing_ok'] for r in records)==sum(r['ttl_phase']=='late' for r in records),'all late',True)
    check(checks,'parallel_and_partial',all(r['parallel_dispatches'] and r['required_partial_windows'] for r in records),'all records',True)
    check(checks,'fresh_postcommit_open',all(r['post_commit_opens'] for r in records if r['family']=='fresh_chain'),'all fresh',True)
    frozen={p:sha(p) for p in validation['frozen_after']}
    check(checks,'frozen.current_hashes',frozen==validation['frozen_after'],frozen,validation['frozen_after'])
    check(checks,'agent.null',all(v is None for k,v in validation['real_agent'].items() if k!='execution_ready') and validation['real_agent']['execution_ready'] is False,validation['real_agent'],'all null/false')
    check(checks,'promotion',validation['promoted'] is False and prereg['promoted'] is False,False,False)
    audit={'schema':'lease-nonopen-overlap-ttl-alias-independent-audit-v1','status':'passed' if all(c['passed'] for c in checks) else 'failed',
           'development':prereg['development'],'raw_runs':len(records),'writer_attempts':sum(r['writer_attempts'] for r in records),
           'checks':checks,'checks_passed':sum(c['passed'] for c in checks),'checks_total':len(checks),
           'record_details':details,'artifact_members_checked':sum(x['artifact_members'] for x in details),
           'physical_outcomes':dict(physical),'normal_policy_missed_AST_refusals':missed,
           'raw_runs_sha256':sha(result/'runs.jsonl'),'validation_sha256':sha(result/'validation.json'),
           'evidence':'independent reconstruction from disk; no driver import; no LLM agents','promoted':False}
    out.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'status':audit['status'],'checks':f"{audit['checks_passed']}/{audit['checks_total']}",
                      'records':audit['raw_runs'],'attempts':audit['writer_attempts'],'artifacts':audit['artifact_members_checked'],
                      'audit_sha256':sha(out)},ensure_ascii=False,indent=2))
    return 0 if audit['status']=='passed' else 1
if __name__=='__main__': raise SystemExit(main())
