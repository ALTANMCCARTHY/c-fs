#!/usr/bin/env python3
"""Freeze and independently audit every v0.42 protocol-baseline result member."""
import hashlib,json,pathlib,re
ROOT=pathlib.Path(__file__).resolve().parents[1]; OUT=ROOT/'results/protocol_baseline_study'
MAN=OUT/'ARTIFACT_MANIFEST.jsonl'; AUD=OUT/'MANIFEST_AUDIT.json'
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def dump(p,x): pathlib.Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
def files(): return sorted(p for p in OUT.rglob('*') if p.is_file() and p not in (MAN,AUD))
fs=files(); rows=[{'path':str(p.relative_to(OUT)),'bytes':p.stat().st_size,'sha256':sha(p)} for p in fs]
MAN.write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in rows))
listed={x['path']:x for x in rows}; disk={str(p.relative_to(OUT)):p for p in files()}; checks=[]
def ck(n,ok,obs=None): checks.append({'check':n,'passed':bool(ok),'observed':obs})
ck('unique',len(listed)==len(rows)); ck('exact-set',set(listed)==set(disk),len(disk)); bad=[k for k,p in disk.items() if listed[k]['sha256']!=sha(p) or listed[k]['bytes']!=p.stat().st_size]; ck('all-member-hashes',not bad,bad)
val=json.loads((OUT/'validation.json').read_text()); audit=json.loads((OUT/'audit.json').read_text()); pre=json.loads((OUT/'PREREGISTRATION.json').read_text()); raw=(OUT/'runs.jsonl').read_text().splitlines()
ck('raw-42',len(raw)==42); ck('validation-474',val['status']=='passed' and val['checks_passed']==val['checks_total']==474); ck('independent-25',audit['status']=='passed' and audit['checks_passed']==audit['checks_total']==25 and audit['required_artifact_members_checked']==468)
ck('raw-hash',val['raw_runs_sha256']==audit['raw_runs_sha256']==sha(OUT/'runs.jsonl')); ck('aggregate',audit['aggregate']=={'pass':30,'fail':12,'escape':12,'silent':6,'ignored':6},audit['aggregate'])
ck('code-snapshots',all(sha(OUT/n)==pre['code_identities'][k] for n,k in [('driver_snapshot.py','driver_sha256'),('worker_snapshot.py','worker_sha256'),('gate_snapshot.py','gate_sha256')]))
ck('real-null',all(v is None for v in val['real_agent_results'].values()) and val['execution_ready'] is False and audit['execution_ready'] is False)
ck('dev03',json.loads((ROOT/'results/protocol_baseline_study_dev_03/validation.json').read_text())['checks_passed']==89)
ck('development-failures','FileNotFoundError' in (ROOT/'campaign/logs/protocol-baseline-dev-01.log').read_text() and 'TypeError' in (ROOT/'results/protocol_baseline_study_dev_01/runs/b00-conflict-A/common-gate.stderr').read_text() and 'keys must be str' in (ROOT/'campaign/logs/protocol-baseline-dev-02.log').read_text())
special=(ROOT/'campaign/logs/protocol-baseline-tests-02.log').read_text(); full=(ROOT/'campaign/logs/full-suite-50.log').read_text(); ck('tests-11','Ran 11 tests in 4.079s' in special and '\nOK\n' in special); ck('full-299','Ran 299 tests in 163.105s' in full and '\nOK\n' in full)
ck('frozen-v41',sha(ROOT/'results/lease_nonopen_overlap_ttl_alias/runs.jsonl')=='a6d7d2cb22cb811f09e74ad1a846b0b8ba54656a662647f941a8a38085a3ec8a')
passed=sum(x['passed'] for x in checks); report={'schema':'strong-protocol-baseline-manifest-audit-v1','status':'passed' if passed==len(checks) else 'failed','members':len(rows),'checks':checks,'checks_passed':passed,'checks_total':len(checks),'manifest_sha256':sha(MAN),'raw_runs_sha256':sha(OUT/'runs.jsonl'),'real_agent_results':val['real_agent_results'],'execution_ready':False}
dump(AUD,report); print(json.dumps({'status':report['status'],'members':len(rows),'checks':f'{passed}/{len(checks)}','manifest_sha256':sha(MAN),'audit_sha256':sha(AUD)},indent=2)); raise SystemExit(0 if passed==len(checks) else 1)
