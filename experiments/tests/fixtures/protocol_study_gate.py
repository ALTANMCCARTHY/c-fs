#!/usr/bin/env python3
"""Arm-blind common gate for deterministic protocol-baseline fixtures."""
import ast, json, os, sys, traceback
from pathlib import Path

def main():
    try:
        work=Path(os.environ['TASK_WORKSPACE']).resolve()
        task=json.loads((work/'task.json').read_text())
        target=work/'contract.py'; source=target.read_text()
        try:
            code=compile(source,str(target),'exec'); compile_pass=True
        except Exception:
            code=None; compile_pass=False
        tests_pass=contract_pass=False
        if compile_pass:
            namespace={'__name__':'__protocol_study_fixture__'}
            try:
                exec(code,namespace)
                if task['kind']=='conflict':
                    tests_pass=namespace['api']()==2 and namespace['api_value'](7)==7
                    required={'api':0,'api_value':1}
                else:
                    tests_pass=namespace['alpha']()==2 and namespace['beta']()==9
                    required={'alpha':0,'beta':0}
            except Exception:
                tests_pass=False
                required={'api':0,'api_value':1} if task['kind']=='conflict' else {'alpha':0,'beta':0}
            tree=ast.parse(source)
            funcs={n.name:n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
            contract_pass=(set(required)<=set(funcs) and all(len(funcs[name].args.args)==argc for name,argc in required.items()))
        result={'schema':'common-gate-result-v1','status':'evaluated','compile_pass':compile_pass,
                'tests_pass':tests_pass,'contract_pass':contract_pass,'task_kind':task['kind'],
                'target_sha256':__import__('hashlib').sha256(source.encode()).hexdigest()}
        out=Path(os.environ['COMMON_GATE_OUTPUT']); tmp=out.with_suffix('.tmp')
        tmp.write_text(json.dumps(result,sort_keys=True)+'\n'); tmp.replace(out)
    except Exception:
        traceback.print_exc(); sys.exit(2)
if __name__=='__main__': main()
