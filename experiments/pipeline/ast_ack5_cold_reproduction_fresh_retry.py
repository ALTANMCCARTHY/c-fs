#!/usr/bin/env python3
"""Fresh full-suite retry after attempt04's isolated live-adapter failure."""
import ast_ack5_cold_reproduction as base
import ast_ack5_cold_reproduction_final as final
import hashlib
import json
from pathlib import Path
import shutil
import sys

BASE = base.ROOT / 'results/ast_ack5_cold_reproduction'
OUT = BASE / 'attempt05'
COLD = Path('/tmp/ack5-integrated-source-cold-attempt05')
ALIAS = Path('/tmp/ack5-frozen-fixture-alias-attempt03')


def isolated(args):
    shell = '''set -euo pipefail
mount --bind "$1" "$2"
mount -o remount,bind,ro "$2"
test -f "$2/FROZEN_FIXTURE_ALIAS_MARKER.json"
test "$(readlink "$3/results/verdict_audit_append")" = "$2/experiments/results/verdict_audit_append"
cd "$3"
exec "$4" "${@:5}"
'''
    return ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
            'ack5-fresh-retry', str(ALIAS), str(PROJECT := base.PROJECT), str(COLD / 'experiments'), sys.executable] + args


def main():
    if OUT.exists() or COLD.exists():
        raise SystemExit('attempt05 paths already exist')
    previous = json.loads((BASE / 'attempt04/COLD_REPRODUCTION_REPORT.json').read_text())
    targeted = json.loads((BASE / 'attempt04/targeted_recheck/TARGETED_RECHECK.json').read_text())
    if not (previous['status'] == 'failed' and previous['suite']['tests_run'] == 299
            and previous['suite']['failed_markers'] == 1 and targeted['passed_runs'] == 3):
        raise SystemExit('attempt04/targeted evidence does not match the registered retry condition')
    final.OUT = OUT
    final.COLD = COLD
    final.ALIAS = ALIAS
    final.isolated = isolated
    rc = final.main()
    report_path = OUT / 'COLD_REPRODUCTION_REPORT.json'
    report = json.loads(report_path.read_text())
    shutil.copyfile(__file__, OUT / 'retry_runner_snapshot.py')
    report.update({
        'fresh_full_retry_of': 'attempt04',
        'attempt04_full_suite_failure_preserved': True,
        'attempt04_failure_class': 'single live-adapter infrastructure_error: missing B receipt',
        'targeted_recheck_report': str(BASE / 'attempt04/targeted_recheck/TARGETED_RECHECK.json'),
        'targeted_recheck_passed': '3/3',
        'targeted_recheck_sha256': hashlib.sha256((BASE / 'attempt04/targeted_recheck/TARGETED_RECHECK.json').read_bytes()).hexdigest(),
        'retry_runner_snapshot_sha256': hashlib.sha256((OUT / 'retry_runner_snapshot.py').read_bytes()).hexdigest(),
        'historical_failure_claim': 'attempt04 failed 1/299; attempt05 is a separate fresh full execution, not a rewrite of attempt04',
    })
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'fresh_retry_status': report['status'],
                      'fresh_retry_tests_run': report.get('suite', {}).get('tests_run'),
                      'attempt04_failure_preserved': True,
                      'targeted_recheck_passed': '3/3',
                      'final_report_sha256': hashlib.sha256(report_path.read_bytes()).hexdigest()}, indent=2))
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
