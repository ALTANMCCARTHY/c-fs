#!/usr/bin/env python3
"""Independent whole-archive reread and cold-run evidence audit; does not rerun frozen tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results/ast_ack5_self_contained/attempt02'
ZIP = OUT / 'ACK5_SELF_CONTAINED_COLD.zip'
EXTRACT = Path('/home/user/ack5-self-contained-bundle-extracted-v2')
COLD = Path('/home/user/ack5-self-contained-cold-output-v2')
EVIDENCE = OUT / 'cold_run'


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    audit_started_at = now()
    checks = []
    def check(name, condition, detail=None):
        checks.append({'name': name, 'passed': bool(condition), 'detail': detail})
    build = json.loads((OUT / 'BUILD_REPORT.json').read_text())
    execution = json.loads((OUT / 'ARCHIVE_COLD_EXECUTION.json').read_text())
    cold = json.loads((EVIDENCE / 'COLD_RUN_REPORT.json').read_text())
    check('build terminal state', build['status'] == 'built_pending_cold_validation', build['status'])
    check('archive execution terminal state', execution['status'] == 'passed', execution['status'])
    check('ZIP byte hash', sha(ZIP) == build['zip_sha256'], sha(ZIP))
    check('ZIP byte length', ZIP.stat().st_size == build['zip_bytes'], ZIP.stat().st_size)
    payload_verified = 0
    crc_verified = 0
    mismatch = []
    with zipfile.ZipFile(ZIP) as zf:
        infos = zf.infolist()
        names = [i.filename for i in infos]
        manifest_bytes = zf.read('ACK5_SELF_CONTAINED_MANIFEST.json')
        manifest = json.loads(manifest_bytes)
        rows = manifest['files']
        by_name = {r['path']: r for r in rows}
        expected_names = set(by_name) | {'ACK5_SELF_CONTAINED_MANIFEST.json'}
        check('ZIP members exact', set(names) == expected_names and len(names) == len(set(names)) == len(rows) + 1,
              {'members': len(names), 'payload': len(rows)})
        safe = all(not PurePosixPath(i.filename).is_absolute() and '..' not in PurePosixPath(i.filename).parts
                   and ((i.external_attr >> 16) & 0o170000) != 0o120000 for i in infos)
        check('ZIP paths safe and non-symlink', safe)
        check('manifest external copy byte equality', manifest_bytes == (OUT / 'ACK5_SELF_CONTAINED_MANIFEST.json').read_bytes())
        check('manifest hash bound to cold report', hashlib.sha256(manifest_bytes).hexdigest() == cold['bundle_manifest_sha256'])
        for index, info in enumerate(infos, 1):
            if info.filename == 'ACK5_SELF_CONTAINED_MANIFEST.json':
                continue
            row = by_name.get(info.filename)
            h = hashlib.sha256()
            crc = 0
            size = 0
            with zf.open(info) as src:
                for block in iter(lambda: src.read(1024 * 1024), b''):
                    h.update(block)
                    crc = zlib.crc32(block, crc)
                    size += len(block)
            if row is not None and size == row['bytes'] and h.hexdigest() == row['sha256']:
                payload_verified += 1
            else:
                mismatch.append(info.filename)
            if (crc & 0xffffffff) == info.CRC:
                crc_verified += 1
            else:
                mismatch.append(info.filename + ':CRC')
            if index % 20000 == 0:
                print(json.dumps({'archive_members_reread': index, 'of': len(infos)}), flush=True)
        check('every payload member byte length and SHA-256', payload_verified == len(rows) and not mismatch,
              {'verified': payload_verified, 'expected': len(rows), 'mismatches': mismatch[:20]})
        check('every payload member CRC', crc_verified == len(rows), {'verified': crc_verified, 'expected': len(rows)})
        fixture_ledger_bytes = zf.read('FIXTURE_ALIAS_MANIFEST.jsonl')
        fixture_rows = [json.loads(x) for x in fixture_ledger_bytes.splitlines() if x]
        check('fixture ledger hash', hashlib.sha256(fixture_ledger_bytes).hexdigest() == manifest['fixture_manifest_sha256'])
        check('fixture ledger cardinality', len(fixture_rows) == 132262 == manifest['fixture_files'], len(fixture_rows))
        fixture_payload = {r['path'][len('fixtures/'):]: r for r in rows if r['path'].startswith('fixtures/')}
        ledger_map = {r['path']: r for r in fixture_rows}
        check('fixture payload exactly matches ledger paths', set(fixture_payload) == set(ledger_map))
        check('every fixture payload hash matches independent ledger', all(
            fixture_payload[p]['sha256'] == r['sha256'] and fixture_payload[p]['bytes'] == r['bytes']
            for p, r in ledger_map.items()))
        source_bytes = zf.read('source/ACK5_INTEGRATED_SOURCE.zip')
        check('nested source ZIP anchor', hashlib.sha256(source_bytes).hexdigest() == build['source_zip_sha256_expected'])
    report = {
        'schema': 'ack5-self-contained-independent-audit-v2', 'started_at': audit_started_at, 'attempt': 2,
        'python': sys.version, 'zip': str(ZIP), 'zip_sha256': sha(ZIP),
        'package_reread': {'payload_verified': payload_verified, 'crc_verified': crc_verified,
                           'mismatches': mismatch, 'members_expected': len(rows) + 1},
        'new_formal_matrix_writes': 0, 'ack5_promoted': False, 'real_agent_results': None,
    }
    check('fresh actual archive extraction', cold['fresh_tree'] is True and cold['archive_extraction'] is True
          and cold['new_process_full_suite'] is True)
    check('standalone bundle payload verification', cold['bundle_payload_verification']['passed'] is True
          and cold['bundle_payload_verification']['actual_files'] == len(rows) + 1)
    check('source extraction verification', cold['source_zip']['extraction']['members'] == 233
          and cold['source_zip']['extraction']['extracted_hashes_passed'] is True)
    check('fixture pre/post hash closure', cold['fixture_alias']['files'] == 132262
          and not cold['fixture_alias']['pre_suite_mismatches'] and not cold['fixture_alias']['post_suite_mismatches']
          and cold['fixture_alias_unchanged'] is True)
    check('full frozen runtime independently materialized', cold['cold_fixture_materialization']['files'] == 132262
          and cold['cold_fixture_materialization']['passed'] is True
          and not cold['cold_fixture_materialization']['mismatches']
          and not cold['cold_fixture_materialization']['missing'])
    check('source overlays full materialized runtime', cold['source_zip'].get('overlay_on_independently_materialized_frozen_runtime') is True)
    prior_path = OUT.parent / 'attempt01/cold_run/COLD_RUN_REPORT.json'
    prior = json.loads(prior_path.read_text())
    check('attempt01 source-overlay failure preserved', (prior['status'], prior['suite']['tests_run'], prior['suite']['failed_markers']) == ('failed', 233, 49)
          and build['prior_attempt01']['erased_or_rewritten'] is False)
    prior_audit = json.loads((OUT.parent / 'attempt01/INDEPENDENT_FAILURE_AUDIT.json').read_text())
    check('attempt01 independent failure-evidence audit', (prior_audit['status'], prior_audit['experiment_status'], prior_audit['suite']['failed_markers']) == ('passed', 'failed', 49)
          and prior_audit['package_reread']['payload_verified'] == 132266
          and prior_audit['package_reread']['crc_verified'] == 132266)
    failed_audit_path = OUT / 'INDEPENDENT_AUDIT_FAILED_01.json'
    failed_audit = json.loads(failed_audit_path.read_text())
    check('first audit false assumption preserved', (failed_audit['status'], failed_audit['passed_checks'], failed_audit['total_checks']) == ('failed', 37, 38)
          and [c['name'] for c in failed_audit['checks'] if not c['passed']] == ['three default-path real-write probes'])
    check('ACK5 and stable defaults remain distinct', cold['default_matches_ack5'] is True
          and cold['fixture_alias']['stable_default_sha256'] == build['frozen_anchors_before']['experiments/cfs/symbol/symbol_diff.py'])
    builds = cold['c_rebuilds']
    check('eight C rebuilds recorded', len(builds) == 8 and cold['c_rebuilds_passed'] is True)
    build_binary_ok = True
    build_source_ok = True
    for row in builds:
        source = COLD / 'cold' / row['source']
        binary = source.with_suffix('.so')
        build_source_ok = build_source_ok and source.is_file() and sha(source) == row['cold_source_sha256']
        build_binary_ok = build_binary_ok and binary.is_file() and sha(binary) == row['cold_binary_sha256']
    check('independent cold C source hashes', build_source_ok)
    check('independent cold C binary hashes', build_binary_ok)
    check('hash relocation cardinality', cold['hash_anchor_relocation']['replacement_count'] == 20
          and len(cold['hash_anchor_relocation']['changed_files']) == 7)
    suite = cold['suite']
    suite_log = EVIDENCE / 'logs/cold-full-suite.log'
    external_suite_log = COLD / 'logs/cold-full-suite.log'
    check('suite process result', suite['returncode'] == 0 and suite['tests_run'] == 299
          and suite['failed_markers'] == 0 and suite['ok_marker'] is True and suite['passed'] is True,
          {k: suite.get(k) for k in ('returncode', 'tests_run', 'failed_markers', 'seconds')})
    check('suite raw log hash and evidence copy', suite_log.is_file() and external_suite_log.is_file()
          and sha(suite_log) == suite['log_sha256'] == sha(external_suite_log))
    check('suite raw log terminal markers', bool(re.search(r'Ran 299 tests in [0-9.]+s', suite_log.read_text()))
          and bool(re.search(r'^OK$', suite_log.read_text(), re.M)))
    probes = cold['default_probes']
    check('three default-path real-write probes', len(probes) == 3 and cold['default_probes_passed'] is True
          and all(p.get('passed') and p.get('observed') == p.get('expected')
                  and ((p.get('expected') == 'admit' and p.get('write_returncode') == 0
                        and p.get('before_sha256') != p.get('after_sha256') == p.get('final_sha256'))
                       or (p.get('expected') == 'deny' and p.get('write_returncode') != 0
                           and p.get('before_sha256') == p.get('final_sha256'))) for p in probes))
    probe_log = EVIDENCE / 'logs/cold-default-probes.log'
    check('probe raw log hash and evidence copy', probe_log.is_file()
          and sha(probe_log) == cold['default_probe_process']['log_sha256'] == sha(COLD / 'logs/cold-default-probes.log'))
    check('self-containment scope exact', cold['source_plus_declared_fixtures_self_contained_claimed'] is True
          and cold['source_only_self_contained_claimed'] is False)
    check('no ACK5 promotion or real-Agent fabrication', cold['ack5_promoted'] is False and cold['real_agent_results'] is None
          and execution['ack5_promoted'] is False and execution['real_agent_results'] is None)
    check('no new formal matrix writes', cold['new_formal_matrix_writes'] == 0 and execution['new_formal_matrix_writes'] == 0)
    anchors_after = {rel: sha(PROJECT / rel) for rel in build['frozen_anchors_before']}
    check('original current anchors unchanged', anchors_after == build['frozen_anchors_before'])
    check('credential path precheck remains empty', build['credential_path_precheck']['passed'] is True
          and build['credential_path_precheck']['hits'] == [])
    report['original_anchors_after'] = anchors_after
    report['passed_checks'] = sum(c['passed'] for c in checks)
    report['total_checks'] = len(checks)
    report['checks'] = checks
    report['status'] = 'passed' if all(c['passed'] for c in checks) else 'failed'
    report['completed_at'] = now()
    report['evidence_boundary'] = ('independent archive byte/CRC/hash reread and cold-evidence recomputation; no test rerun, '
                                   'no new formal matrix, no ACK5 promotion, no real-Agent evidence')
    report_path = OUT / 'INDEPENDENT_AUDIT.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    shutil.copyfile(__file__, OUT / 'independent_audit_snapshot.py')
    print(json.dumps({'status': report['status'], 'checks': f"{report['passed_checks']}/{report['total_checks']}",
                      'payload_verified': payload_verified, 'crc_verified': crc_verified,
                      'report_sha256': sha(report_path), 'completed_at': report['completed_at']}, indent=2))
    return 0 if report['status'] == 'passed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
