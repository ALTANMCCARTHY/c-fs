#!/usr/bin/env python3
"""Three targeted rechecks of the single attempt04 live-adapter failure."""
import ast_ack5_cold_reproduction as base
import ast_ack5_cold_reproduction_final as final
import hashlib
import json
import os
from pathlib import Path

OUT = base.ROOT / 'results/ast_ack5_cold_reproduction/attempt04/targeted_recheck'
TEST = 'tests.test_agent_channel_cd_adversarial.AdversarialMatchedCDTests.test_verdict_error_identity_and_observations'


def main():
    if OUT.exists():
        raise SystemExit('targeted recheck already exists')
    OUT.mkdir()
    env = dict(os.environ)
    for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
        env.pop(key, None)
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0', PYTHONNOUSERSITE='1')
    runs = []
    for index in range(3):
        run = base.run_logged(final.isolated(['-m', 'unittest', TEST]), OUT / f'recheck-{index + 1:02d}.log', env=env, timeout=120)
        runs.append({'index': index + 1, 'returncode': run['returncode'], 'ok': run['returncode'] == 0 and '\nOK\n' in run['stderr'],
                     'seconds': run['seconds'], 'log_sha256': run['log_sha256'], 'stderr': run['stderr']})
    report = {'schema': 'ack5-cold-targeted-recheck-v1', 'test': TEST, 'runs': runs,
              'passed_runs': sum(r['ok'] for r in runs), 'total_runs': 3,
              'interpretation': 'targeted timing recheck only; does not erase the failed full-suite run or create real-Agent evidence',
              'real_agent_results': None}
    path = OUT / 'TARGETED_RECHECK.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed_runs': report['passed_runs'], 'total_runs': 3,
                      'report_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                      'runs': [{k: r[k] for k in ('index', 'returncode', 'ok', 'seconds')} for r in runs]}, indent=2))
    return 0 if report['passed_runs'] == 3 else 1


if __name__ == '__main__':
    raise SystemExit(main())
