#!/usr/bin/env python3
"""Extract the actual self-contained ZIP to an empty external directory and execute its runner."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results/ast_ack5_self_contained/attempt02'
ZIP = OUT / 'ACK5_SELF_CONTAINED_COLD.zip'
EXTRACT = Path('/home/user/ack5-self-contained-bundle-extracted-v2')
COLD_OUTPUT = Path('/home/user/ack5-self-contained-cold-output-v2')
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
    if EXTRACT.exists() or COLD_OUTPUT.exists() or EVIDENCE.exists():
        raise SystemExit('external extraction, cold output, or evidence directory already exists')
    report = {
        'schema': 'ack5-self-contained-archive-execution-v2', 'started_at': now(), 'attempt': 2,
        'status': 'in_progress', 'zip': str(ZIP), 'zip_sha256': sha(ZIP),
        'external_extraction': str(EXTRACT), 'external_cold_output': str(COLD_OUTPUT),
        'original_project_data_used_as_input': False, 'new_formal_matrix_writes': 0,
        'ack5_promoted': False, 'real_agent_results': None,
    }
    report_path = OUT / 'ARCHIVE_COLD_EXECUTION.json'
    def save():
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    save()
    try:
        with zipfile.ZipFile(ZIP) as zf:
            infos = zf.infolist()
            safe = all(not PurePosixPath(i.filename).is_absolute()
                       and '..' not in PurePosixPath(i.filename).parts
                       and ((i.external_attr >> 16) & 0o170000) != 0o120000 for i in infos)
            if not safe or len({i.filename for i in infos}) != len(infos):
                raise RuntimeError('unsafe or duplicate archive member')
            EXTRACT.mkdir()
            zf.extractall(EXTRACT)
        report['extraction'] = {'members': len(infos), 'safe_members': safe, 'completed': True}
        command = [sys.executable, str(EXTRACT / 'run_cold.py'), '--output', str(COLD_OUTPUT)]
        report['command'] = command
        proc = subprocess.run(command)
        report['runner_returncode'] = proc.returncode
        EVIDENCE.mkdir()
        shutil.copyfile(COLD_OUTPUT / 'COLD_RUN_REPORT.json', EVIDENCE / 'COLD_RUN_REPORT.json')
        shutil.copytree(COLD_OUTPUT / 'logs', EVIDENCE / 'logs')
        shutil.copyfile(__file__, OUT / 'archive_execution_runner_snapshot.py')
        cold_report = json.loads((COLD_OUTPUT / 'COLD_RUN_REPORT.json').read_text())
        report.update(status='passed' if proc.returncode == 0 and cold_report.get('status') == 'passed' else 'failed',
                      cold_report_status=cold_report.get('status'),
                      cold_report_sha256=sha(EVIDENCE / 'COLD_RUN_REPORT.json'),
                      suite={k: cold_report.get('suite', {}).get(k) for k in ('returncode', 'tests_run', 'failed_markers', 'ok_marker', 'seconds', 'log_sha256')},
                      source_plus_declared_fixtures_self_contained_claimed=cold_report.get('source_plus_declared_fixtures_self_contained_claimed'),
                      completed_at=now())
        save()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report['status'] == 'passed' else 2
    except Exception as exc:
        report.update(status='failed', completed_at=now(), error=f'{type(exc).__name__}: {exc}')
        save()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
