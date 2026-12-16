"""Build and verify the v0.24 source/experiment packages and checksum manifest."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
PDF_SHA = 'b043031ce1cdc0e4e9c66acd8b33ccaa59fda07a2a80781060d0b98f21121f15'
TEX_SHA = 'fd9be4ca6dcd3e687e57726519a1f1f9985fe46632420b47a5c73aa0469ab125'


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def add_file(z: zipfile.ZipFile, path: Path, arcname: str) -> None:
    arc = Path(arcname)
    assert not arc.is_absolute() and '..' not in arc.parts
    z.write(path, arcname)


def main() -> None:
    pdf = ROOT / 'CMU工作论文_零配合多Agent写时协调.pdf'
    shutil.copyfile(ROOT / 'paper/main.pdf', pdf)
    src_out = ROOT / 'CMU工作论文_v0.24_源码图件.zip'
    with zipfile.ZipFile(ROOT / 'CMU工作论文_v0.22_源码图件.zip') as old:
        src_names = old.namelist()
    src_names = ['experiments/results/MILESTONE_v24.md' if n == 'experiments/results/MILESTONE_v22.md' else n for n in src_names]
    with zipfile.ZipFile(src_out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in src_names:
            add_file(z, ROOT / name, name)
    with zipfile.ZipFile(src_out) as z:
        assert z.testzip() is None
        assert hashlib.sha256(z.read('paper/main.pdf')).hexdigest() == PDF_SHA
        assert hashlib.sha256(z.read('paper/main.tex')).hexdigest() == TEX_SHA
        milestone = z.read('experiments/results/MILESTONE_v24.md')
        assert b'label_match=18' in milestone and b'label_mismatch=0' in milestone

    members = set()
    with zipfile.ZipFile(ROOT / '零配合写时协调_v0.22_实验包.zip') as old:
        for name in old.namelist():
            if (ROOT / name).is_file():
                members.add(name)
    for pattern in ['experiments/pipeline/*.py', 'experiments/tests/*.py', 'experiments/campaign/logs/*', 'experiments/campaign/*.json', 'experiments/campaign/daily/*.md']:
        for path in ROOT.glob(pattern):
            if path.is_file() and not path.name.startswith('package-v24'):
                members.add(str(path.relative_to(ROOT)))
    for name in ['experiments/results/MILESTONE_v23.md', 'experiments/results/MILESTONE_v24.md', 'experiments/assets/agenticflict/AgenticFlict/src/extractor.py']:
        assert (ROOT / name).is_file()
        members.add(name)
    for directory in [
        'experiments/results/agent_task_admission/executable_probe',
        'experiments/results/agenticflict_replay/archive_preflight',
        'experiments/results/agenticflict_replay/formal',
        'experiments/results/agenticflict_replay/formal_relative_path_failure',
        'experiments/results/agenticflict_replay/formal_github_oid_semantics_failure',
        'experiments/results/agenticflict_replay/oid_semantics_paired',
    ]:
        for path in (ROOT / directory).rglob('*'):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if path.name == 'pr_table.csv' or 'work' in rel.parts or '.git' in rel.parts:
                continue
            members.add(str(rel))
    exp_out = ROOT / '零配合写时协调_v0.24_实验包.zip'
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
            for n in names
        )
        summary = json.loads(z.read('experiments/results/agenticflict_replay/formal/summary.json'))
        audit = json.loads(z.read('experiments/results/agenticflict_replay/formal/audit.json'))
        paired = json.loads(z.read('experiments/results/agenticflict_replay/oid_semantics_paired/summary.json'))
        assert (summary['independent_executable_replay_count'], summary['observed_conflict_count'], summary['label_match_count'], summary['label_mismatch_count']) == (18, 9, 18, 0)
        assert summary['status_counts'] == {'clean_merge': 9, 'infrastructure_error': 2, 'textual_conflict': 9}
        assert all(v is None for v in summary['real_agent_results'].values())
        assert audit['all_record_structural_checks_pass'] and audit['all_count_and_selection_checks_pass']
        assert audit['infrastructure_error_class_counts'] == {'anonymous_clone_unavailable': 2}
        assert paired['paired_record_count'] == 7 and paired['corrected_label_match_count'] == 7 and paired['all_cleanup_ok']
        log = z.read('experiments/campaign/logs/full-suite-28.log').decode()
        assert 'Ran 129 tests in 65.519s' in log and '\nOK\n' in log

    items = [
        pdf, ROOT / 'paper/main.tex', ROOT / 'paper/README.md', ROOT / '论文初稿_零配合多Agent写时协调.md',
        ROOT / 'experiments/results/MILESTONE_v24.md', src_out, exp_out,
        ROOT / 'experiments/results/agenticflict_replay/formal/summary.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/audit.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/run_config.json',
        ROOT / 'experiments/results/agenticflict_replay/oid_semantics_paired/summary.json',
        ROOT / 'experiments/results/agenticflict_replay/archive_preflight/archive_audit.json',
        ROOT / 'experiments/pipeline/agenticflict_replay.py', ROOT / 'experiments/pipeline/agenticflict_archive.py',
        ROOT / 'experiments/pipeline/agenticflict_oid_audit.py', ROOT / 'experiments/pipeline/agenticflict_replay_audit.py',
        ROOT / 'experiments/pipeline/package_v24.py',
        ROOT / 'experiments/tests/test_agenticflict_replay.py', ROOT / 'experiments/tests/test_agenticflict_archive.py',
        ROOT / 'experiments/campaign/logs/full-suite-28.log', ROOT / 'experiments/campaign/logs/agenticflict-formal-audit-01.log',
        ROOT / 'experiments/campaign/logs/agenticflict-oid-paired-audit-03.log', ROOT / 'experiments/campaign/logs/agenticflict-formal-replay-04.log',
        ROOT / 'experiments/campaign/logs/paper-v24-build-03.log', ROOT / 'experiments/results/agent_task_admission/executable_probe/summary.json',
        ROOT / 'experiments/campaign/queue.json', ROOT / 'experiments/campaign/heartbeat.json', ROOT / 'experiments/campaign/recovery.json',
        ROOT / 'experiments/campaign/daily/2026-12-07.md',
    ]
    sums = ROOT / 'v0.24_SHA256SUMS.txt'
    sums.write_text(''.join(f'{sha(path)}  {path.relative_to(ROOT)}\n' for path in items))
    print(json.dumps({
        'source_zip': {'members': len(src_names), 'bytes': src_out.stat().st_size, 'sha256': sha(src_out)},
        'experiment_zip': {'members': len(members), 'bytes': exp_out.stat().st_size, 'sha256': sha(exp_out)},
        'checksum_entries': len(items), 'pdf_sha256': sha(pdf),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
