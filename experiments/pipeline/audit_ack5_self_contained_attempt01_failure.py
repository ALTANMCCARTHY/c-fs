#!/usr/bin/env python3
"""Audit attempt01 package integrity and failed terminal evidence without rerunning it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import zipfile
import zlib

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_self_contained/attempt01'
ZIP = OUT / 'ACK5_SELF_CONTAINED_COLD.zip'


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    started = now()
    build = json.loads((OUT / 'BUILD_REPORT.json').read_text())
    execution = json.loads((OUT / 'ARCHIVE_COLD_EXECUTION.json').read_text())
    cold = json.loads((OUT / 'cold_run/COLD_RUN_REPORT.json').read_text())
    analysis = json.loads((OUT / 'FAILURE_ANALYSIS.json').read_text())
    index = json.loads((OUT.parent / 'ATTEMPT_INDEX.json').read_text())
    checks = []
    def check(name, condition, detail=None):
        checks.append({'name': name, 'passed': bool(condition), 'detail': detail})
    check('build terminal state', build['status'] == 'built_pending_cold_validation')
    check('failed execution preserved', execution['status'] == 'failed' and execution['runner_returncode'] == 2)
    check('relocation preserves hashes', index['attempt01']['byte_hashes_unchanged'] is True
          and index['attempt01']['zip_sha256'] == build['zip_sha256'])
    check('ZIP byte hash', sha(ZIP) == build['zip_sha256'])
    check('ZIP byte length', ZIP.stat().st_size == build['zip_bytes'])
    payload_verified = crc_verified = 0
    mismatches = []
    with zipfile.ZipFile(ZIP) as zf:
        infos = zf.infolist()
        manifest_bytes = zf.read('ACK5_SELF_CONTAINED_MANIFEST.json')
        manifest = json.loads(manifest_bytes)
        rows = manifest['files']
        by_name = {r['path']: r for r in rows}
        names = [i.filename for i in infos]
        check('members exact and unique', len(names) == len(set(names)) == len(rows) + 1
              and set(names) == {r['path'] for r in rows} | {'ACK5_SELF_CONTAINED_MANIFEST.json'})
        check('safe non-symlink paths', all(not PurePosixPath(i.filename).is_absolute()
              and '..' not in PurePosixPath(i.filename).parts
              and ((i.external_attr >> 16) & 0o170000) != 0o120000 for i in infos))
        check('manifest external copy equality', manifest_bytes == (OUT / 'ACK5_SELF_CONTAINED_MANIFEST.json').read_bytes())
        for info in infos:
            if info.filename == 'ACK5_SELF_CONTAINED_MANIFEST.json':
                continue
            row = by_name[info.filename]
            h = hashlib.sha256(); crc = 0; size = 0
            with zf.open(info) as src:
                for block in iter(lambda: src.read(1024 * 1024), b''):
                    h.update(block); crc = zlib.crc32(block, crc); size += len(block)
            if size == row['bytes'] and h.hexdigest() == row['sha256']:
                payload_verified += 1
            else:
                mismatches.append(info.filename)
            if (crc & 0xffffffff) == info.CRC:
                crc_verified += 1
            else:
                mismatches.append(info.filename + ':CRC')
    check('all payload hashes and lengths', payload_verified == len(rows) and not mismatches,
          {'verified': payload_verified, 'expected': len(rows), 'mismatches': mismatches[:10]})
    check('all payload CRCs', crc_verified == len(rows))
    check('fresh archive extraction recorded', cold['fresh_tree'] is True and cold['archive_extraction'] is True)
    check('bundle payload verification passed despite experiment failure', cold['bundle_payload_verification']['passed'] is True)
    check('failed suite exact', (cold['suite']['tests_run'], cold['suite']['failed_markers'], cold['suite']['ok_marker'], cold['status']) == (233, 49, False, 'failed'))
    suite_log = OUT / 'cold_run/logs/cold-full-suite.log'
    check('suite raw log bound', sha(suite_log) == cold['suite']['log_sha256'])
    check('suite terminal counts', 'Ran 233 tests in 106.426s' in suite_log.read_text()
          and 'FAILED (failures=1, errors=48)' in suite_log.read_text())
    check('failure analysis test IDs', analysis['failed_test_count'] == len(analysis['failed_test_ids']) == 49)
    check('failure analysis missing paths', analysis['missing_absolute_paths'] == 26
          and analysis['missing_classes'] == {'configs': 1, 'frozen_results': 24, 'provenance': 1})
    check('C rebuilds and default probes remain separately true', len(cold['c_rebuilds']) == 8
          and cold['c_rebuilds_passed'] is True and len(cold['default_probes']) == 3 and cold['default_probes_passed'] is True)
    check('fixture hashes unchanged', cold['fixture_alias_unchanged'] is True)
    check('self-containment not claimed', cold['source_plus_declared_fixtures_self_contained_claimed'] is False
          and cold['source_only_self_contained_claimed'] is False)
    check('no new matrix or promotion or real-Agent claim', cold['new_formal_matrix_writes'] == 0
          and cold['ack5_promoted'] is False and cold['real_agent_results'] is None)
    report = {
        'schema': 'ack5-self-contained-attempt01-independent-failure-audit-v1',
        'audit_started_at': started, 'completed_at': now(), 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'audit_status_meaning': 'package and failed-evidence integrity audit only; the experiment itself remains failed',
        'experiment_status': 'failed', 'suite': {'tests_run': 233, 'failed_markers': 49},
        'package_reread': {'payload_verified': payload_verified, 'crc_verified': crc_verified, 'mismatches': mismatches},
        'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks), 'checks': checks,
        'zip_sha256': sha(ZIP), 'cold_report_sha256': sha(OUT / 'cold_run/COLD_RUN_REPORT.json'),
        'failure_analysis_sha256': sha(OUT / 'FAILURE_ANALYSIS.json'),
        'new_tests_or_formal_writes': 0, 'ack5_promoted': False, 'real_agent_results': None,
        'python': sys.version,
    }
    path = OUT / 'INDEPENDENT_FAILURE_AUDIT.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'experiment_status': 'failed',
                      'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'payload_verified': payload_verified, 'crc_verified': crc_verified,
                      'report_sha256': sha(path)}, indent=2))
    return 0 if report['status'] == 'passed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
