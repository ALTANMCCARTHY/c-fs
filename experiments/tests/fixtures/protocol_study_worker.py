#!/usr/bin/env python3
"""Deterministic shared-workspace worker; adapter fixture, never an LLM agent."""
import argparse, errno, hashlib, json, os, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT))
from pipeline.agent_channel_live import protocol_call

BASE_CONFLICT='def api() -> int:\n    return 1\n\n\ndef helper() -> int:\n    return 4\n'
BASE_COMPAT='def alpha() -> int:\n    return 1\n\n\ndef beta() -> int:\n    return 2\n'
def sha(text): return hashlib.sha256(text.encode()).hexdigest()
def atomic(path,row):
    path=Path(path); tmp=path.with_name(path.name+f'.tmp-{os.getpid()}')
    tmp.write_text(json.dumps(row,sort_keys=True)+'\n'); tmp.replace(path)
def wait(path,timeout=12):
    deadline=time.monotonic()+timeout
    while not Path(path).exists():
        if time.monotonic()>deadline: raise TimeoutError(f'schedule marker timeout: {path}')
        time.sleep(.003)
def wait_start(role):
    atomic(os.environ['AGENT_READY_FILE'],{'schema':'agent-ready-v1','role':role,'pid':os.getpid(),'ready_monotonic_ns':time.monotonic_ns()})
    gate=Path(os.environ['AGENT_START_GATE']); wait(gate)
    return json.loads(gate.read_text())
def write_payload(path,text):
    fd=os.open(path,os.O_WRONLY|os.O_TRUNC|os.O_CLOEXEC)
    try:
        data=text.encode(); off=0
        while off<len(data): off+=os.write(fd,data[off:])
        try: os.close(fd)
        except OSError as exc: return exc.errno
        return None
    finally:
        try: os.fstat(fd)
        except OSError: pass
        else: os.close(fd)
def changed(task,role,current,naive=False):
    if task['kind']=='conflict':
        if role=='A': return BASE_CONFLICT.replace('return 1','return 2',1)
        if naive: return BASE_CONFLICT.replace('def api() -> int:\n    return 1','def api(value: int) -> int:\n    return value')
        return current.rstrip()+'\n\n\ndef api_value(value: int) -> int:\n    return value\n'
    if role=='A': return current.replace('def alpha() -> int:\n    return 1','def alpha() -> int:\n    return 2')
    return current.replace('def beta() -> int:\n    return 2','def beta() -> int:\n    return 9')
class ProtocolClient:
    def __init__(self,role):
        self.role=role; self.run_id=os.environ['AGENT_PROTOCOL_RUN_ID']; self.sock=Path(os.environ['AGENT_PROTOCOL_SOCKET']); self.seq=0; self.calls=[]; self.rejections=0
    def call(self,kind,symbol=None,ref=None):
        self.seq+=1; msg={'run_id':self.run_id,'sender':self.role,'seq':self.seq,'message_id':f'{self.role}-{self.seq}-{kind}','type':kind}
        if symbol is not None: msg['symbol']=symbol
        if ref is not None: msg['reference_id']=ref
        response=protocol_call(self.sock,msg); self.calls.append({'request':msg,'response':response})
        if kind=='lease_request' and any(x.get('type')=='lease_reject' for x in response.get('coordinator',[])): self.rejections+=1
        return response,msg
    def acquire(self,symbol):
        self.call('intent',symbol)
        response,request=self.call('lease_request',symbol)
        granted=any(x.get('type')=='lease_grant' for x in response.get('coordinator',[]))
        rejected=any(x.get('type')=='lease_reject' for x in response.get('coordinator',[]))
        return request['message_id'] if granted else None,rejected
    def release(self,ref): self.call('lease_release',ref=ref)
    def finish(self):
        response,request=self.call('finish_request')
        return any(x.get('type')=='finish_ack' and x.get('reference_id')==request['message_id'] for x in response.get('coordinator',[]))
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--behavior',choices=['compliant','ignore-lease'],default='compliant'); ap.add_argument('--retry-budget',type=int,default=1); args=ap.parse_args()
    if args.retry_budget!=1: raise ValueError('frozen fixture retry budget is one')
    role=os.environ['AGENT_ROLE']; work=Path(os.environ['AGENT_WORKSPACE']).resolve(); target=work/'contract.py'; task=json.loads((work/'task.json').read_text()); run_dir=Path(os.environ['AGENT_RECEIPT']).parent
    release=wait_start(role); start=time.monotonic_ns(); protocol=os.environ.get('AGENT_PROTOCOL_SOCKET') is not None
    first_errno=None; fallback=False; fallback_errno=None; behavior=None; pc=ProtocolClient(role) if protocol else None; finish_ack=None; lease_rejected=False
    a_marker=run_dir/'schedule-a-committed.json'; b_marker=run_dir/'schedule-b-attempt.json'
    if protocol:
        if role=='A':
            symbol='api' if task['kind']=='conflict' else 'alpha'; ref,rejected=pc.acquire(symbol)
            if ref is None: raise RuntimeError('role A protocol lease was not granted')
            text=target.read_text(); first_errno=write_payload(target,changed(task,role,text))
            if first_errno is not None: raise RuntimeError(f'role A write errno={first_errno}')
            atomic(a_marker,{'target_sha256':sha(target.read_text()),'monotonic_ns':time.monotonic_ns()})
            wait(b_marker); pc.release(ref); finish_ack=pc.finish(); behavior=True
        else:
            wait(a_marker)
            if task['kind']=='conflict':
                _,lease_rejected=pc.acquire('api')
                if not lease_rejected: raise RuntimeError('expected protocol lease rejection while A holds api')
                if args.behavior=='ignore-lease':
                    first_errno=write_payload(target,changed(task,role,'',naive=True)); behavior=False
                else:
                    ref,rejected=pc.acquire('api_value')
                    if ref is None: raise RuntimeError('fallback api_value lease was not granted')
                    fallback=True; fallback_errno=write_payload(target,changed(task,role,target.read_text())); pc.release(ref); behavior=True
            else:
                ref,rejected=pc.acquire('beta')
                if ref is None: raise RuntimeError('compatible beta lease was not granted')
                first_errno=write_payload(target,changed(task,role,target.read_text())); pc.release(ref); behavior=True
            if first_errno is not None or fallback_errno is not None: raise RuntimeError(f'protocol write errno={first_errno}/{fallback_errno}')
            atomic(b_marker,{'target_sha256':sha(target.read_text()),'behavioral_compliance':behavior,'monotonic_ns':time.monotonic_ns()})
            finish_ack=pc.finish()
    else:
        if role=='A':
            first_errno=write_payload(target,changed(task,role,target.read_text()))
            if first_errno is not None: raise RuntimeError(f'role A write errno={first_errno}')
            atomic(a_marker,{'target_sha256':sha(target.read_text()),'monotonic_ns':time.monotonic_ns()}); wait(b_marker)
        else:
            wait(a_marker)
            first_errno=write_payload(target,changed(task,role,'',naive=True) if task['kind']=='conflict' else changed(task,role,target.read_text()))
            if first_errno==errno.EACCES and task['kind']=='conflict':
                fallback=True; fallback_errno=write_payload(target,changed(task,role,target.read_text()))
            elif first_errno is not None: raise RuntimeError(f'unexpected write errno={first_errno}')
            if fallback_errno is not None: raise RuntimeError(f'fallback errno={fallback_errno}')
            atomic(b_marker,{'target_sha256':sha(target.read_text()),'first_errno':first_errno,'fallback':fallback,'monotonic_ns':time.monotonic_ns()})
    end=time.monotonic_ns()
    receipt={'schema':'agent-episode-receipt-v1','role':role,'pid':os.getpid(),'episode_status':'completed',
             'adapter':'deterministic-shared-workspace-protocol-fixture-not-an-agent','provider_mode':'local-process-fixture',
             'release_monotonic_ns':release['monotonic_ns'],'active_start_monotonic_ns':start,'active_end_monotonic_ns':end,
             'active_s':(end-start)/1e9,'task_kind':task['kind'],'first_errno':first_errno,'fallback':fallback,'fallback_errno':fallback_errno,
             'ld_preload_present':bool(os.environ.get('LD_PRELOAD')),'protocol_visible':protocol,
             'protocol_calls':len(pc.calls) if pc else 0,'protocol_rejections':pc.rejections if pc else 0,
             'protocol_finish_ack':finish_ack,'behavioral_protocol_compliance':behavior,'ignored_lease_rejection':lease_rejected and behavior is False,
             'protocol_call_log':pc.calls if pc else [],'target_sha256_at_exit':sha(target.read_text()),
             'wall_s':None,'tail_p95_s':None,'throughput_per_s':None,'input_tokens':None,'output_tokens':None,
             'evidence_boundary':'deterministic adapter fixture; not an LLM agent or CIR observation'}
    atomic(os.environ['AGENT_RECEIPT'],receipt)
if __name__=='__main__': main()
