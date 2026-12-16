"""Build and verify the v0.26 source/experiment packages and checksum manifest."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

import pymupdf

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
PDF_SHA = '969b573d9416cd44f5a74b07a3f2ddfe9d6f3d8e425410b9b0fdd8cc942b6378'
TEX_SHA = '8edfac65d5cc4ca20a975fe40d8b187e5ff8efd1c7a29f979d9e03b204ee1d4f'


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def add_file(z: zipfile.ZipFile, path: Path, arcname: str) -> None:
    arc = Path(arcname)
    assert path.is_file(), path
    assert not arc.is_absolute() and '..' not in arc.parts
    z.write(path, arcname)


def main() -> None:
    pdf = ROOT / 'CMU工作论文_零配合多Agent写时协调.pdf'
    shutil.copyfile(ROOT / 'paper/main.pdf', pdf)
    assert sha(pdf) == PDF_SHA and sha(ROOT / 'paper/main.tex') == TEX_SHA
    with pymupdf.open(pdf) as doc:
        assert doc.page_count == 42
        first = doc[0].get_text('text', sort=True)
        assert 'Version 0.26' in first and 'credentialed concurrent execution.' in first
        refs = '\n'.join(doc[i].get_text('text', sort=True) for i in (40, 41))
        assert refs.count('[22]') == 1 and '[1]' in refs

    src_out = ROOT / 'CMU工作论文_v0.26_源码图件.zip'
    with zipfile.ZipFile(ROOT / 'CMU工作论文_v0.25_源码图件.zip') as old:
        src_names = old.namelist()
    src_names = ['experiments/results/MILESTONE_v26.md' if n == 'experiments/results/MILESTONE_v25.md' else n for n in src_names]
    assert len(src_names) == 46
    with zipfile.ZipFile(src_out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in src_names:
            add_file(z, ROOT / name, name)
    with zipfile.ZipFile(src_out) as z:
        assert z.testzip() is None
        assert hashlib.sha256(z.read('paper/main.pdf')).hexdigest() == PDF_SHA
        assert hashlib.sha256(z.read('paper/main.tex')).hexdigest() == TEX_SHA
        milestone = z.read('experiments/results/MILESTONE_v26.md').decode()
        assert '12 项协议检查' in milestone and '16 项观察检查' in milestone
        assert '153/153' in milestone and 'execution_ready=false' in milestone

    members = set()
    with zipfile.ZipFile(ROOT / '零配合写时协调_v0.25_实验包.zip') as old:
        for name in old.namelist():
            if (ROOT / name).is_file():
                members.add(name)
    for pattern in ['experiments/pipeline/*.py', 'experiments/tests/*.py', 'experiments/campaign/logs/*', 'experiments/campaign/*.json', 'experiments/campaign/daily/*.md']:
        for path in ROOT.glob(pattern):
            if path.is_file() and not path.name.startswith(('package-v24', 'package-v25', 'package-v26')):
                members.add(str(path.relative_to(ROOT)))
    for name in [
        'experiments/results/MILESTONE_v25.md',
        'experiments/results/MILESTONE_v26.md',
        'experiments/assets/agenticflict/AgenticFlict/src/extractor.py',
        'experiments/assets/cooperbench/python_reference_constraints.txt',
        'experiments/campaign/AGENT_BASELINE_MATRIX.md',
        'experiments/README.md',
    ]:
        assert (ROOT / name).is_file()
        members.add(name)
    for directory in [
        'experiments/results/agent_task_admission/executable_probe',
        'experiments/results/agent_task_admission/multilanguage_reference',
        'experiments/results/agenticflict_replay/archive_preflight',
        'experiments/results/agenticflict_replay/formal',
        'experiments/results/agenticflict_replay/formal_relative_path_failure',
        'experiments/results/agenticflict_replay/formal_github_oid_semantics_failure',
        'experiments/results/agenticflict_replay/oid_semantics_paired',
        'experiments/results/agent_protocol_observation',
        'experiments/results/agent_protocol_observation_dev_01',
        'experiments/results/agent_protocol_observation_dev_02',
        'experiments/results/agent_protocol_observation_dev_03',
    ]:
        for path in (ROOT / directory).rglob('*'):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if path.name == 'pr_table.csv' or 'work' in rel.parts or '.git' in rel.parts or 'repo_cache' in rel.parts:
                continue
            members.add(str(rel))
    exp_out = ROOT / '零配合写时协调_v0.26_实验包.zip'
    with zipfile.ZipFile(exp_out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in sorted(members):
            add_file(z, ROOT / name, name)
    with zipfile.ZipFile(exp_out) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert not any(
            n.endswith('.tar.gz')
            or n.endswith('pr_table.csv')
            or 'repo_cache' in n
            or (n.startswith('experiments/results/agenticflict_replay/') and '/work/' in n)
            or (n.startswith('experiments/results/agent_task_admission/multilanguage_reference/') and '/work/' in n)
            or '/.git/' in n
            for n in names
        )
        base = 'experiments/results/agent_task_admission/multilanguage_reference/'
        summary = json.loads(z.read(base + 'summary.json'))
        recovered = json.loads(z.read(base + 'recovered_admission.json'))
        assert summary['cumulative_local_reference_admission_count'] == 3
        assert summary['confirmatory_t1_count'] == 0
        assert all(v is None for v in summary['real_agent_results'].values())
        assert recovered['post_cleanup_cumulative_count'] == 4
        channel_base = 'experiments/results/agent_protocol_observation/'
        validation = json.loads(z.read(channel_base + 'validation.json'))
        assert validation['all_checks'] is True
        assert len(validation['protocol']['checks']) == 12
        assert len(validation['observation']['checks']) == 16
        assert validation['observation']['source_events'] == 74
        assert validation['observation']['observations'] == 37
        assert validation['observation']['outcome_counts'] == {
            'admitted': 9, 'contract_refusal': 27,
            'non_contract_refusal': 0, 'verdict_error': 1,
        }
        assert all(v is None for v in validation['real_agent_results'].values())
        assert validation['execution_readiness']['confirmatory_execution_ready'] is False
        assert validation['execution_readiness']['live_stream_integration_complete'] is False
        observations = [json.loads(line) for line in z.read(channel_base + 'observations.jsonl').decode().splitlines() if line]
        assert len(observations) == 37
        assert len({row['observation_id'] for row in observations}) == 37
        assert all(row['exposure'] == {'exposed': True, 'read': None, 'behavior_uptake': None} for row in observations)
        raw_observations = z.read(channel_base + 'observations.jsonl').decode()
        assert str(ROOT) not in raw_observations and 'cfs-shadow' not in raw_observations
        adversarial = z.read(channel_base + 'protocol-adversarial.jsonl').decode()
        assert 'DO_NOT_LOG_OR_ACCEPT' not in adversarial
        log = z.read('experiments/campaign/logs/full-suite-31.log').decode()
        assert 'Ran 153 tests in 67.341s' in log and '\nOK\n' in log

    items = [
        pdf, ROOT / 'paper/main.tex', ROOT / 'paper/README.md', ROOT / '论文初稿_零配合多Agent写时协调.md',
        ROOT / 'experiments/results/MILESTONE_v26.md', src_out, exp_out,
        ROOT / 'experiments/results/agent_protocol_observation/validation.json',
        ROOT / 'experiments/results/agent_protocol_observation/observations.jsonl',
        ROOT / 'experiments/results/agent_protocol_observation/observation-receipts.jsonl',
        ROOT / 'experiments/results/agent_protocol_observation/protocol-happy.jsonl',
        ROOT / 'experiments/results/agent_protocol_observation/protocol-adversarial.jsonl',
        ROOT / 'experiments/pipeline/agent_channel_adapters.py',
        ROOT / 'experiments/pipeline/agent_channel_validation.py',
        ROOT / 'experiments/tests/test_agent_channel_adapters.py',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/summary.json',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/recovered_admission.json',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/cleanup_recovery.json',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/audit.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/summary.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/audit.json',
        ROOT / 'experiments/campaign/logs/full-suite-31.log',
        ROOT / 'experiments/campaign/logs/agent-channel-validation-formal-02.log',
        ROOT / 'experiments/campaign/logs/agent-channel-tests-02.log',
        ROOT / 'experiments/campaign/logs/paper-v26-build-04.log',
        ROOT / 'experiments/pipeline/package_v26.py',
        ROOT / 'experiments/campaign/queue.json', ROOT / 'experiments/campaign/heartbeat.json',
        ROOT / 'experiments/campaign/recovery.json', ROOT / 'experiments/campaign/daily/2026-12-07.md',
    ]
    sums = ROOT / 'v0.26_SHA256SUMS.txt'
    sums.write_text(''.join(f'{sha(path)}  {path.relative_to(ROOT)}\n' for path in items))
    print(json.dumps({
        'source_zip': {'members': len(src_names), 'bytes': src_out.stat().st_size, 'sha256': sha(src_out)},
        'experiment_zip': {'members': len(members), 'bytes': exp_out.stat().st_size, 'sha256': sha(exp_out)},
        'checksum_entries': len(items), 'pdf_sha256': sha(pdf),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
