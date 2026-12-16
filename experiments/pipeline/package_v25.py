"""Build and verify the v0.25 source/experiment packages and checksum manifest."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

import pymupdf

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
PDF_SHA = 'bc9db756ffbcff403e5b338ab4a5f011812450c5fe3749ab8811982a00e5727f'
TEX_SHA = '4d1b7c7ef6cae26a037cdf2a548b69156dc85d26b5883d5e4db9b7655dd1ccb5'


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def add_file(z: zipfile.ZipFile, path: Path, arcname: str) -> None:
    arc = Path(arcname)
    assert path.is_file()
    assert not arc.is_absolute() and '..' not in arc.parts
    z.write(path, arcname)


def main() -> None:
    pdf = ROOT / 'CMU工作论文_零配合多Agent写时协调.pdf'
    shutil.copyfile(ROOT / 'paper/main.pdf', pdf)
    assert sha(pdf) == PDF_SHA and sha(ROOT / 'paper/main.tex') == TEX_SHA
    with pymupdf.open(pdf) as doc:
        assert doc.page_count == 41
        first = doc[0].get_text('text', sort=True)
        assert 'Version 0.25' in first and 'credentialed concurrent execution.' in first

    src_out = ROOT / 'CMU工作论文_v0.25_源码图件.zip'
    with zipfile.ZipFile(ROOT / 'CMU工作论文_v0.24_源码图件.zip') as old:
        src_names = old.namelist()
    src_names = ['experiments/results/MILESTONE_v25.md' if n == 'experiments/results/MILESTONE_v24.md' else n for n in src_names]
    with zipfile.ZipFile(src_out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in src_names:
            add_file(z, ROOT / name, name)
    with zipfile.ZipFile(src_out) as z:
        assert z.testzip() is None
        assert hashlib.sha256(z.read('paper/main.pdf')).hexdigest() == PDF_SHA
        assert hashlib.sha256(z.read('paper/main.tex')).hexdigest() == TEX_SHA
        milestone = z.read('experiments/results/MILESTONE_v25.md')
        assert '严格本批 `local_reference_admission=2/3`'.encode() in milestone
        assert '累计 **4/40**'.encode() in milestone

    members = set()
    with zipfile.ZipFile(ROOT / '零配合写时协调_v0.24_实验包.zip') as old:
        for name in old.namelist():
            if (ROOT / name).is_file():
                members.add(name)
    for pattern in ['experiments/pipeline/*.py', 'experiments/tests/*.py', 'experiments/campaign/logs/*', 'experiments/campaign/*.json', 'experiments/campaign/daily/*.md']:
        for path in ROOT.glob(pattern):
            if path.is_file() and not path.name.startswith(('package-v24', 'package-v25')):
                members.add(str(path.relative_to(ROOT)))
    for name in [
        'experiments/results/MILESTONE_v24.md',
        'experiments/results/MILESTONE_v25.md',
        'experiments/assets/agenticflict/AgenticFlict/src/extractor.py',
        'experiments/assets/cooperbench/python_reference_constraints.txt',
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
    ]:
        for path in (ROOT / directory).rglob('*'):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if path.name == 'pr_table.csv' or 'work' in rel.parts or '.git' in rel.parts or 'repo_cache' in rel.parts:
                continue
            members.add(str(rel))
    exp_out = ROOT / '零配合写时协调_v0.25_实验包.zip'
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
        cleanup = json.loads(z.read(base + 'cleanup_recovery.json'))
        audit = json.loads(z.read(base + 'audit.json'))
        assert summary['cumulative_local_reference_admission_count'] == 3
        assert summary['batch_local_reference_admission_count'] == 2
        assert summary['confirmatory_t1_count'] == 0
        assert all(v is None for v in summary['real_agent_results'].values())
        assert recovered['post_cleanup_cumulative_count'] == 4
        assert recovered['post_cleanup_batch_count'] == 3
        assert cleanup['residual_count_before'] == 6 and cleanup['residual_count_after'] == 0
        assert cleanup['all_residuals_removed'] is True
        assert audit['all_structural_checks_pass'] is True
        assert audit['post_cleanup_cumulative_count'] == 4
        log = z.read('experiments/campaign/logs/full-suite-30.log').decode()
        assert 'Ran 141 tests in 100.410s' in log and '\nOK\n' in log

    items = [
        pdf, ROOT / 'paper/main.tex', ROOT / 'paper/README.md', ROOT / '论文初稿_零配合多Agent写时协调.md',
        ROOT / 'experiments/results/MILESTONE_v25.md', src_out, exp_out,
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/summary.json',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/recovered_admission.json',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/cleanup_recovery.json',
        ROOT / 'experiments/results/agent_task_admission/multilanguage_reference/audit.json',
        ROOT / 'experiments/results/agent_task_admission/executable_probe/summary.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/summary.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/audit.json',
        ROOT / 'experiments/results/agenticflict_replay/formal/run_config.json',
        ROOT / 'experiments/pipeline/t1_multilanguage_reference.py',
        ROOT / 'experiments/pipeline/t1_rust_reference.py',
        ROOT / 'experiments/pipeline/t1_multilanguage_finalize.py',
        ROOT / 'experiments/pipeline/t1_multilanguage_cleanup.py',
        ROOT / 'experiments/pipeline/t1_multilanguage_audit.py',
        ROOT / 'experiments/pipeline/package_v25.py',
        ROOT / 'experiments/tests/test_t1_multilanguage_reference.py',
        ROOT / 'experiments/tests/test_t1_multilanguage_recovery.py',
        ROOT / 'experiments/assets/cooperbench/python_reference_constraints.txt',
        ROOT / 'experiments/campaign/logs/full-suite-30.log',
        ROOT / 'experiments/campaign/logs/t1-multilanguage-audit-01.log',
        ROOT / 'experiments/campaign/logs/t1-multilanguage-finalize-01.log',
        ROOT / 'experiments/campaign/logs/t1-multilanguage-cleanup-recovery-01.log',
        ROOT / 'experiments/campaign/logs/paper-v25-build-03.log',
        ROOT / 'experiments/campaign/queue.json', ROOT / 'experiments/campaign/heartbeat.json',
        ROOT / 'experiments/campaign/recovery.json', ROOT / 'experiments/campaign/daily/2026-12-07.md',
    ]
    sums = ROOT / 'v0.25_SHA256SUMS.txt'
    sums.write_text(''.join(f'{sha(path)}  {path.relative_to(ROOT)}\n' for path in items))
    print(json.dumps({
        'source_zip': {'members': len(src_names), 'bytes': src_out.stat().st_size, 'sha256': sha(src_out)},
        'experiment_zip': {'members': len(members), 'bytes': exp_out.stat().st_size, 'sha256': sha(exp_out)},
        'checksum_entries': len(items), 'pdf_sha256': sha(pdf),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
