#!/usr/bin/env python3
"""Read-only joint audit for CMU/Chinese v0.55, ACK5 formal and cold-reproduction evidence."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import zipfile

import fitz
import numpy as np

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'paper/audit_v55.json'
checks: list[dict] = []


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(name: str, actual, expected) -> None:
    checks.append({'name': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})


def hash_check(name: str, relative: str, expected: str) -> None:
    path = ROOT / relative
    check(name, sha(path) if path.is_file() else 'MISSING', expected)


def dig(obj, *keys, default=None):
    for key in keys:
        if not isinstance(obj, dict) or key not in obj:
            return default
        obj = obj[key]
    return obj


def load(relative: str):
    return json.loads((ROOT / relative).read_text())


def main() -> int:
    pdf_path = ROOT / 'paper/main.pdf'
    tex_path = ROOT / 'paper/main.tex'
    chinese_path = ROOT / '论文初稿_零配合多Agent写时协调.md'
    visual_path = ROOT / 'paper/visual_review_v55.json'
    build_path = ROOT / 'paper/main.log'
    campaign_build_path = ROOT / 'experiments/campaign/logs/paper-v55-build-02.log'
    doc = fitz.open(pdf_path)
    pdf_text = '\n'.join(page.get_text() for page in doc)
    normalized_pdf = re.sub(r'\s+', ' ', pdf_text)
    tex = tex_path.read_text()
    chinese = chinese_path.read_text()
    visual = json.loads(visual_path.read_text())
    build = build_path.read_text()

    check('pdf-pages', len(doc), 80)
    check('pdf-version', 'Version 0.55' in doc[0].get_text(), True)
    check('abstract-closes-page-one', 'credentialed concurrent execution.' in doc[0].get_text()
          and 'Keywords:' not in doc[0].get_text(), True)
    check('references-22', (ROOT / 'paper/main.bbl').read_text().count('\\bibitem'), 22)
    check('tex-version', 'Version 0.55' in tex, True)
    check('tex-old-version-absent', 'Version 0.54 ---' in tex, False)
    for label, text in {
        'pdf-formal-writes': '1,800 real',
        'pdf-formal-audit': '1,987/1,987',
        'pdf-stats-audit': '1,008/1,008',
        'pdf-prereg-audit': '71/71',
        'pdf-propagation': '45/45',
        'pdf-cold-initial-audit': '81/81',
        'pdf-cold-final-audit': '32/32',
        'pdf-cold-fixtures': '132,262',
        'pdf-cold-source-only-boundary': 'source-only self-containment remains false',
        'pdf-cold-attempt01': '50 errors and one failure',
        'pdf-cold-targeted': '3/3',
        'pdf-cold-enospc': 'ENOSPC',
        'pdf-latency': '+1.897',
        'pdf-unknown': '60 unknown observations',
        'pdf-unpromoted': 'ACK5 remains unpromoted',
        'pdf-real-null': 'real-agent outcomes remain null',
        'pdf-self-contained-members': '132,267-member',
        'pdf-self-contained-fresh': 'fresh archive-extracted 299/299 run',
        'pdf-self-contained-audit': '39/39 independent whole-archive checks',
        'pdf-self-contained-mountpoint': 'original absolute path remains',
    }.items():
        check(label, text in normalized_pdf, True)
    for token in ['Warning', 'Overfull', 'Underfull', 'undefined', 'Undefined', 'Error', 'Fatal']:
        check('build-clean:' + token, token in build, False)
    check('visual-status', visual['status'], 'passed')
    check('visual-count', (visual['checks_passed'], visual['checks_total']), (7, 7))
    check('visual-pdf-binding', visual['pdf_sha256'], sha(pdf_path))
    check('visual-pages', visual['pdf_pages'], len(doc))
    check('visual-null', visual['real_agent_results'], None)
    for page in visual['pages']:
        image = ROOT / 'paper/.preview/v55' / f"page-{page['page']:03d}.png"
        check('visual-image:' + str(page['page']), image.is_file() and image.stat().st_size > 10000, True)
    for label, text in {
        'chinese-version': '版本：v0.55', 'chinese-formal': '1,800 次正式真实写入',
        'chinese-audit': '1987/1987', 'chinese-stats': '1008/1008',
        'chinese-propagation': '45/45', 'chinese-cold-initial-audit': '81/81',
        'chinese-cold-final-audit': '32/32', 'chinese-cold-fixtures': '132,262',
        'chinese-cold-source-only': '源码-only 自包含', 'chinese-cold-enospc': 'ENOSPC',
        'chinese-cold-recovery': '20 处哈希迁移', 'chinese-cold-real-null': '真实 Agent 指标继续为空',
        'chinese-pdf-hash': sha(pdf_path),
        'chinese-tex-hash': sha(tex_path), 'chinese-visual-hash': sha(visual_path),
        'chinese-real-null': '真实 Agent 结果仍为空',
        'chinese-self-contained-members': '132,267 成员',
        'chinese-self-contained-fresh': '新鲜 299/299',
        'chinese-self-contained-audit': '39/39',
        'chinese-self-contained-boundary': '跨平台可移植',
    }.items():
        check(label, text in chinese, True)

    hash_check('pdf-current', 'paper/main.pdf', 'cf048cf4db939bf8d89a39ab75c78f22c5e2fc38a5a20744c34b591f2cba3956')
    hash_check('tex-current', 'paper/main.tex', 'a427b1b56919ee800813dce9d0d3d83106e5a027da8753f0e379eda2ce6f8bab')
    hash_check('visual-current', 'paper/visual_review_v55.json', 'ccc09f63fded341544e5c6655f356c2a1d677c1a3b3b15ce38f7723955090c49')
    hash_check('rollback-pdf-v53', 'paper/main_v53.pdf', 'c4aa63a4239cbbcdb006df0603911b464a8465804edef45eb9abb906dd15af61')
    hash_check('rollback-tex-v53', 'paper/main_v53.tex', '5e4f8485f736ac736c264aafe9dbdadb3903e6b382a3ddf6d2d51fa585e343e8')
    hash_check('rollback-chinese-v53', 'experiments/results/chinese_draft_v53.md', 'bfd1e5aedbb524586b9b9395e2d3647a017883b59ccd944988239144ac7cafee')
    hash_check('old-audit-v53', 'paper/audit_v53.json', '47a8a2dc71dcb7088b739b815cfa0a3738606c57970c5d36c5a0c6f45ae9c625')
    hash_check('old-visual-v53', 'paper/visual_review_v53.json', 'a3e0aaa0603db387de442e9296186c9c9f61e68a6b2b5557adb7aba2c6766db1')
    hash_check('rollback-pdf-v54', 'paper/main_v54.pdf', 'd2277801235956646659c37faab232b799cbb1e9fa15d4f178c5dfcdb7883152')
    hash_check('rollback-tex-v54', 'paper/main_v54.tex', '1974bc880c145b98536cc5f0b0cf20fb32f83c320d4ac18a6e16f098a1c6dadb')
    hash_check('rollback-chinese-v54', 'experiments/results/chinese_draft_v54.md', '932b491f0dd0145c79d405d29b74c299ed25d4e458b052deca52066b8af7be39')
    hash_check('old-audit-v54', 'paper/audit_v54.json', '1d738a23b1df16e91d0131df5d3c170cb210dc60a0fc098e84a7198c9d079fa7')
    hash_check('old-visual-v54', 'paper/visual_review_v54.json', '36bfbdf7c3623c9ac08cd383153e4fea5a656865a67a98c88559acfc4ad75139')

    anchors = {
        'stable-source': ('experiments/cfs/symbol/symbol_diff.py', '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'),
        'ack1-source': ('experiments/cfs/symbol/symbol_diff_ack1.py', '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e'),
        'ack2-source': ('experiments/cfs/symbol/symbol_diff_ack2.py', '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7'),
        'ack3-source': ('experiments/cfs/symbol/symbol_diff_ack3.py', '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344'),
        'ack4-source': ('experiments/cfs/symbol/symbol_diff_ack4.py', '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6'),
        'ack5-source': ('experiments/cfs/symbol/symbol_diff_ack5.py', 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'),
        'ack1-prereg': ('experiments/results/ast_contract_semantics_ack1/PREREGISTRATION.json', '4d6d281f525ab4da4cd9e4a2b5af8c0a009d4215800d7c1317ad6b5138425107'),
        'ack1-raw': ('experiments/results/ast_contract_semantics_ack1/runs.jsonl', 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc'),
        'ack1-summary': ('experiments/results/ast_contract_semantics_ack1/summary.json', 'b29ec1a52eec0fda4d4f63f7291640870fd996495282b77064012c76042d3f68'),
        'ack1-audit': ('experiments/results/ast_contract_semantics_ack1/audit.json', '464bea22bd8d06758ff66354bdfa2e792886516310167fea31d22df7c5ef457b'),
        'ack2-prereg': ('experiments/results/ast_decorator_semantics_ack2/PREREGISTRATION.json', 'f89735542ca15443acde129ba1eb547cfe2cadff4143e504a44a1aefaa4049d9'),
        'ack2-raw': ('experiments/results/ast_decorator_semantics_ack2/runs.jsonl', '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231'),
        'ack2-summary': ('experiments/results/ast_decorator_semantics_ack2/summary.json', '7e38fc5db0f4cec530d25dc0d115e77103df193d308eea3e171fec621701dff5'),
        'ack2-audit': ('experiments/results/ast_decorator_semantics_ack2/audit.json', 'c5211f86150c21862ef2fba3067193600291d0b1d5183b7b619d6871b248beae'),
        'ack3-prereg': ('experiments/results/ast_nested_factory_ack3/PREREGISTRATION.json', '75a5cb3e9718f1ba5346d4764629352cef0501f2887ee75ab776cf13e13d2982'),
        'ack3-raw': ('experiments/results/ast_nested_factory_ack3/runs.jsonl', '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a'),
        'ack3-summary': ('experiments/results/ast_nested_factory_ack3/summary.json', '4fe4c75324981e1b1a9372acc475ce41bc7d94b11a0276c9e0a0cab02d14a0fc'),
        'ack3-audit': ('experiments/results/ast_nested_factory_ack3/audit.json', '130b7999f2aea74038ddf8051490dece6b9c9d8525cedb0aa47b9ace499263de'),
        'ack3-compat': ('experiments/results/ast_nested_factory_ack3_compat.json', 'acc1bfddc7ee65e50f745ceffa5c948c1fcb6cf038c336126ebc6f3752050848'),
        'ack3-lexical': ('experiments/results/ast_nested_factory_ack3_scope_checks.json', '991b845916a4b64758dcfafbe983743a3a37074f15fe7c7fe37425d7e752099b'),
        'ack4-prereg': ('experiments/results/ast_indirect_return_ack4/PREREGISTRATION.json', 'b7602862435a61a2b096c15367f2712e0d7602526223880bb8e431c97aef9d06'),
        'ack4-raw': ('experiments/results/ast_indirect_return_ack4/runs.jsonl', '4551b291d26e04a94bcb24ebfc21667dc73928e3c21aac9abeb8a41068d658cd'),
        'ack4-summary': ('experiments/results/ast_indirect_return_ack4/summary.json', '62a0ebbfe2ad6e831c2341a07b3d2366d1ac0c5eecb1a6bc3090c80a18e42f0f'),
        'ack4-audit': ('experiments/results/ast_indirect_return_ack4/audit.json', '8ff3f9a7cfbc9193876f3424a1702e2094abf665e9a00262bf21739aa99225ad'),
        'ack4-compat': ('experiments/results/ast_indirect_return_ack4_compat.json', '82e868f2860f491a92c104a145ce2e33e5b689cfecf77e1a127f558c157fe9e9'),
        'ack4-stats-plan': ('experiments/results/ast_indirect_return_ack4_statistics/ANALYSIS_PLAN.json', '8c3a0e1b0475a974f8e639c622be78ab50e132779756ca21aa5e12c0ea467c2a'),
        'ack4-stats-summary': ('experiments/results/ast_indirect_return_ack4_statistics/analysis_summary.json', '6461a47f3511b1e3f563c6d6d6bc7462f903bc5ebc45ff6ff126bb4fbdb1970a'),
        'ack4-stats-npz': ('experiments/results/ast_indirect_return_ack4_statistics/bootstrap_replicates.npz', 'c711e8050c58a062409db4d3fd14ebb8de88e89a14d5fb17b86c6928a154b8fd'),
        'ack4-stats-audit': ('experiments/results/ast_indirect_return_ack4_statistics/audit.json', 'c04ad3f8b364a2c4312bd91defc520394b9c1a05de83ed8746486d7a65fc35e1'),
        'ack5-precheck-plan': ('experiments/results/ast_ack5_candidate_precheck/attempt04/PRECHECK_PLAN.json', 'a2e38a970dc1c3268dde7c78b2b23157721fab8d34b58dd6e850a67ab5106bc5'),
        'ack5-precheck-raw': ('experiments/results/ast_ack5_candidate_precheck/attempt04/runs.jsonl', 'eebcdad10ce452e7d565ebd7ddeb91cde8362a4c0c7699dd0af7628b95b8ff7f'),
        'ack5-precheck-summary': ('experiments/results/ast_ack5_candidate_precheck/attempt04/summary.json', '250b31e7c5649c080fcad7868f6da262e872d1053793f506f8ae67a590e0bcf0'),
        'ack5-precheck-audit': ('experiments/results/ast_ack5_candidate_precheck/attempt04/audit.json', '131293e34574887856e4721e8aef41e454c360e5aa73a920bf5b860f56c3b7af'),
        'ack5-precheck-core': ('experiments/results/ast_ack5_candidate_precheck/attempt04/core_regression.json', '353d11d4a9160caa128aaf4ff48d7ad96a5bc7b087a99f674259acbb0dc3112c'),
        'ack5-formal-prereg': ('experiments/results/ast_ack5_formal/attempt01/PREREGISTRATION.json', '1fd6a328a2eadc79a761b336253df3ffa88370096a117fd7d0707f76dda7dc97'),
        'ack5-formal-prereg-audit': ('experiments/results/ast_ack5_formal/attempt01/PREREGISTRATION_AUDIT.json', 'ec0eaa8c5a839862ee21a9e6a3057a8e4fea3cf03b3732fd050823d38dee6d89'),
        'ack5-formal-raw': ('experiments/results/ast_ack5_formal/attempt01/runs.jsonl', 'c0d1d09d4da6f9436e9a3f4f97fd1cdf8433c00a01e27bcf25e3b0548405621d'),
        'ack5-formal-summary': ('experiments/results/ast_ack5_formal/attempt01/summary.json', '37985d316288303fb71561b7e940f30f9af0ba64df885e66af8822c376085c12'),
        'ack5-formal-audit': ('experiments/results/ast_ack5_formal/attempt01/audit.json', '85ee4e41418d7d1a5c25a71a9834bcbd2a9efa887b95024021de0353ac3b34dd'),
        'ack5-formal-core': ('experiments/results/ast_ack5_formal/attempt01/core_regression.json', 'a6a6af94369ded6c9fd02fd07db380c2c6501615bce21ae8feb7ead170ee3175'),
        'ack5-formal-core-log': ('experiments/results/ast_ack5_formal/attempt01/core_regression.log', 'febab54d3e3f618600864115148c25b6a5918362bd7bb609721c1cdc7593580a'),
        'ack5-formal-runner': ('experiments/pipeline/ast_ack5_formal.py', '43542c7c782a649b387bf2a20bfaed974d3e156fc5964f49bac609994ba1de7e'),
        'ack5-prereg-auditor': ('experiments/pipeline/ast_ack5_formal_prereg_audit.py', '2b6b7da21c2c53982c3caac509d47d7008b371919e8df9ece9d35b717f4098af'),
        'ack5-formal-auditor': ('experiments/pipeline/ast_ack5_formal_audit.py', 'a1eb2df3e4dd7e7bc52910e36428ffb092a653303697aac229ebe8c4997c4825'),
        'ack5-stats-plan': ('experiments/results/ast_ack5_formal_statistics/ANALYSIS_PLAN.json', '6e2b92322ef1ecfb4004487bb46a5bcea910cdf695fbc0ad0eed470630d2746d'),
        'ack5-stats-summary': ('experiments/results/ast_ack5_formal_statistics/analysis_summary.json', '57074a74a7f424cdb1e49bffbb41602b3c05e0b05ba4244ba6f0c1e23ad759ce'),
        'ack5-stats-scenarios': ('experiments/results/ast_ack5_formal_statistics/scenario_outcomes.csv', '827b0b6c06c6c8026faffe7812e46fc024d72172ccbdb2afe45017877cfe7e02'),
        'ack5-stats-pairs': ('experiments/results/ast_ack5_formal_statistics/paired_latency_deltas.csv', 'd9656d43dc84c0a2284ae7536981f425f2c4c51907810c4b5b086a375dd16c78'),
        'ack5-stats-npz': ('experiments/results/ast_ack5_formal_statistics/bootstrap_replicates.npz', 'ba6cfe1c6eaac28c226df494830854b6878bc8e944c05981382cfb8ff7f067aa'),
        'ack5-stats-audit': ('experiments/results/ast_ack5_formal_statistics/audit.json', '64398c79c69c8ca575670920b6f2137519b89737fe4843b31e25d49f39d06f8a'),
        'ack5-stats-runner': ('experiments/pipeline/ast_ack5_formal_statistics.py', 'efc9063ef342d3b458e373895fdd6b54d8da397dd2cbe217c9b8daeb182c900d'),
        'ack5-stats-auditor': ('experiments/pipeline/ast_ack5_formal_statistics_audit.py', '03ab4d6beb62ad7f538bf6c783497893f69b7122cb78f9c0106d7c0d54510ec6'),
        'ack5-prop-report': ('experiments/results/ast_source_propagation_ack5/PROPAGATION_REPORT.json', '3169f53e8899f35e595ce86a553e5ca194ef2cc013eec584fcc92cb6ee7699f1'),
        'ack5-prop-audit': ('experiments/results/ast_source_propagation_ack5/audit.json', '8cfedf37593746ccbdcb97704773fb17a659fabc887c585ab475e053ca1052fc'),
        'ack5-prop-zip': ('experiments/results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip', 'eae7497076413ad96ba39c613badba2ff719de335a160bea87370b921e979ccb'),
        'ack5-prop-runner': ('experiments/pipeline/ast_source_propagation_ack5.py', '82f35c201e37474928589dc173319c4a94df20e149f55167ee4703e13d4f9625'),
        'ack5-prop-auditor': ('experiments/pipeline/ast_source_propagation_ack5_audit.py', '222b337239c37d09946cce776c205b9e2e44eada9f14d10b45ddeecd409711e9'),
        'cold-attempt01-report': ('experiments/results/ast_ack5_cold_reproduction/attempt01/COLD_REPRODUCTION_REPORT.json', '5196cd856e6d157b56e20adb39a61b28b938d307a089d0dd5c85da615ac445a4'),
        'cold-attempt01-inventory': ('experiments/results/ast_ack5_cold_reproduction/attempt01/FAILURE_INVENTORY.json', '658af911ca0519c1ead2bdd3d3d10493eb72c671000cf4c5c8cb4c2f3a92f0e4'),
        'cold-attempt03-report': ('experiments/results/ast_ack5_cold_reproduction/attempt03/COLD_REPRODUCTION_REPORT.json', '91cfb66e051f723a9596d6a8120e7a262ed8a0cb47d038ea0b841bd3c27eff3c'),
        'cold-attempt04-report': ('experiments/results/ast_ack5_cold_reproduction/attempt04/COLD_REPRODUCTION_REPORT.json', '8f6c7a79d9b91f5367b45fe96ec0e7f531e3ce09f7503dac2b7ece03a1c1b7da'),
        'cold-fixture-manifest': ('experiments/results/ast_ack5_cold_reproduction/attempt03/FIXTURE_ALIAS_MANIFEST.jsonl', 'f3f4408bed0eebeb1c5f859650b9a22316cf2f2bb690397f02a9ee09c2832392'),
        'cold-targeted-recheck': ('experiments/results/ast_ack5_cold_reproduction/attempt04/targeted_recheck/TARGETED_RECHECK.json', '9c216eb30eb2f780bfe8c5ed7aff8c4229d6ee84776278daf12246f18daac9e9'),
        'cold-enospc-report': ('experiments/results/ast_ack5_cold_reproduction/attempt05/COLD_REPRODUCTION_REPORT.json', 'd6ed2010ad07c713fe6f3d559d7662729848e0dc215d3bad459af5fb36ad16f3'),
        'cold-cleanup-record': ('experiments/results/ast_ack5_cold_reproduction/attempt05/STAGING_CLEANUP.json', '91192bff6a9aa11c0eadbad96fcafc6524f3d2b864dc4f7eb1711c077a28975d'),
        'cold03-recovery': ('experiments/results/ast_ack5_cold_reproduction/attempt05/COLD03_RECOVERY.json', '3f902cf3ca2314a3dbb391ef9c09796253511f933193dcc2ec79e67e4efc9726'),
        'cold-final-report': ('experiments/results/ast_ack5_cold_reproduction/attempt05/RERUN_REPORT.json', '2e4389c711cc514217454d85b09f4d3ac4660af6a916ea8d57d37bacbedfe12b'),
        'cold-final-log': ('experiments/results/ast_ack5_cold_reproduction/attempt05/cold-full-suite-rerun.log', 'ad8165eafa069535993455c2ec91691f9248f90a73da312c27e7a125b5b65a25'),
        'cold-independent-audit': ('experiments/results/ast_ack5_cold_reproduction/INDEPENDENT_AUDIT.json', 'ed10367004c387578fd48a8579c932291e629338f0fe0574aabefa808839011b'),
        'cold-final-independent-audit': ('experiments/results/ast_ack5_cold_reproduction/FINAL_INDEPENDENT_AUDIT.json', '7f41fa38aa959bbe2ad254344b5031452ff2969dd80da88df4fed77f5ab42bf3'),
        'self-contained-zip': ('experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip', '907e3c0de341dabda5d65faac4ab80ab501532a5ccaa2be90e2f37d36e8e7ece'),
        'self-contained-manifest': ('experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_MANIFEST.json', '04967a3907a41eb2ac26492f342621178b1ee7092d53428720dade976d547afb'),
        'self-contained-build': ('experiments/results/ast_ack5_self_contained/attempt02/BUILD_REPORT.json', '3676955da8fa26c76d0ec065328c237d7a067c73580931d90953fc089ea5c533'),
        'self-contained-execution': ('experiments/results/ast_ack5_self_contained/attempt02/ARCHIVE_COLD_EXECUTION.json', '93f14bd28b3090f5dc67d2949364993754232666bba80aa76dcd63b4e5438e6e'),
        'self-contained-cold-report': ('experiments/results/ast_ack5_self_contained/attempt02/cold_run/COLD_RUN_REPORT.json', 'f8af80ef0872ee6f3d4017a6b43ba8c6da6b813565d10db4722817081fc111a3'),
        'self-contained-suite-log': ('experiments/results/ast_ack5_self_contained/attempt02/cold_run/logs/cold-full-suite.log', 'e4d699a0d699db16a950ef4d3fb27026e7a986b33ebf2f0eae9989343cdc9fb8'),
        'self-contained-independent-audit': ('experiments/results/ast_ack5_self_contained/attempt02/INDEPENDENT_AUDIT.json', 'acce6124c7345a5fbcbcb5017117c6346631419158de1365623c5e39ed91e763'),
        'self-contained-builder': ('experiments/pipeline/build_ack5_self_contained_bundle_v2.py', '303914af50fb984e0962e95b65856cac9b4ab3d806282764a5afd8e78d957c3e'),
        'self-contained-runner': ('experiments/pipeline/ack5_self_contained_runner_v2.py', '9efbfacf2aebe7c83e751d254112a091d616842322a07fd9a2929c7daeba7036'),
        'self-contained-attempt01-failure': ('experiments/results/ast_ack5_self_contained/attempt01/cold_run/COLD_RUN_REPORT.json', '8d5f261cf01480b768a16b284b09e27f6c3ffe5e3a1eba85310b98cf15a50caa'),
        'self-contained-attempt01-failure-audit': ('experiments/results/ast_ack5_self_contained/attempt01/INDEPENDENT_FAILURE_AUDIT.json', '98a5612b4c15f0bfda502567d78772b18b270416aed7bb60d04187e36b234d45'),
    }
    for name, (relative, expected) in anchors.items():
        hash_check(name, relative, expected)

    prereg = load('experiments/results/ast_ack5_formal/attempt01/PREREGISTRATION.json')
    preaudit = load('experiments/results/ast_ack5_formal/attempt01/PREREGISTRATION_AUDIT.json')
    formal = load('experiments/results/ast_ack5_formal/attempt01/summary.json')
    formal_audit = load('experiments/results/ast_ack5_formal/attempt01/audit.json')
    stats = load('experiments/results/ast_ack5_formal_statistics/analysis_summary.json')
    stats_audit = load('experiments/results/ast_ack5_formal_statistics/audit.json')
    prop = load('experiments/results/ast_source_propagation_ack5/PROPAGATION_REPORT.json')
    prop_audit = load('experiments/results/ast_source_propagation_ack5/audit.json')
    check('formal-design', (prereg['seed'], prereg['repetitions_per_case'], prereg['planned_real_gated_writes']), (2026120927, 12, 1800))
    check('formal-candidate-bound', prereg['source_hashes']['ack5'], 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1')
    check('prereg-audit', (preaudit['status'], preaudit['checks_passed'], preaudit['new_gated_writes']), ('passed', 71, 0))
    check('formal-totals', (formal['status'], formal['real_gated_writes'], formal['planned_real_gated_writes']), ('passed', 1800, 1800))
    check('ack3-errors', (formal['counts']['ack3']['missed_refusals'], formal['counts']['ack3']['false_refusals']), (156, 36))
    check('ack4-errors', (formal['counts']['ack4']['missed_refusals'], formal['counts']['ack4']['false_refusals']), (96, 60))
    check('ack5-errors', (formal['counts']['ack5']['missed_refusals'], formal['counts']['ack5']['false_refusals']), (0, 0))
    check('ack5-totals', (formal['counts']['ack5']['parse_failures_closed'], formal['counts']['ack5']['semantic_unknown'], formal['counts']['ack5']['semantic_admits'], formal['counts']['ack5']['semantic_nonparse_denies']), (24, 60, 348, 528))
    check('formal-no-inconsistency', tuple(sum(formal['counts'][arm][field] for arm in ('ack3', 'ack4', 'ack5')) for field in ('prereg_decision_mismatches', 'direct_gate_mismatches', 'unexpected_final', 'release_errors')), (0, 0, 0, 0))
    check('formal-core', (formal['core_regression']['tests_run'], formal['core_regression']['passed']), (11, True))
    check('formal-independent-audit', (formal_audit['status'], formal_audit['checks_passed'], formal_audit['checks_total']), ('passed', 1987, 1987))
    check('formal-audit-new-writes', formal_audit['formal_gate_writes_added_by_audit'], 0)
    check('formal-real-agent-null', formal['real_agent_results'], {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'uptake': None})
    check('formal-not-promoted', formal['ack5_promoted'], False)
    raw_rows = [json.loads(x) for x in (ROOT / 'experiments/results/ast_ack5_formal/attempt01/runs.jsonl').read_text().splitlines() if x]
    check('raw-row-count', len(raw_rows), 1800)
    check('raw-unknown-unscored', all(r['expected'] == 'unknown' and not r['missed_refusal'] and not r['false_refusal'] for r in raw_rows if r['expected'] == 'unknown'), True)

    check('stats-design', (stats['seed'], stats['bootstrap_replicates'], stats['new_gated_writes']), (2026120928, 10000, 0))
    check('stats-scenario-shape', (stats['scenario_rows'], stats['paired_latency_rows']), (150, 840))
    check('stats-audit', (stats_audit['status'], stats_audit['checks_passed'], stats_audit['checks_total']), ('passed', 1008, 1008))
    check('stats-audit-new-writes', stats_audit['new_gated_writes'], 0)
    check('stats-real-null', stats['real_agent_results'], None)
    check('stats-not-promoted', stats['ack5_promoted'], False)
    check('stats-ack4-mean', stats['latency_comparisons']['ack5-vs-ack4']['mean_delta_ms'], 1.8968899383166682)
    check('stats-ack4-interval', stats['latency_comparisons']['ack5-vs-ack4']['fixed_case_block_bootstrap_mean_ci95'], [0.797965236154033, 2.8908261472519197])
    check('stats-repairs-ack3', stats['paired_discordance']['ack5-vs-ack3'], {'denial_scenarios_repaired': 13, 'denial_regressions': 0, 'admit_scenarios_repaired': 3, 'admit_regressions': 0})
    check('stats-repairs-ack4', stats['paired_discordance']['ack5-vs-ack4'], {'denial_scenarios_repaired': 8, 'denial_regressions': 0, 'admit_scenarios_repaired': 5, 'admit_regressions': 0})
    with (ROOT / 'experiments/results/ast_ack5_formal_statistics/scenario_outcomes.csv').open(newline='') as f:
        scenario_rows = list(csv.DictReader(f))
    with (ROOT / 'experiments/results/ast_ack5_formal_statistics/paired_latency_deltas.csv').open(newline='') as f:
        pair_rows = list(csv.DictReader(f))
    check('stats-scenario-csv-count', len(scenario_rows), 150)
    check('stats-pair-csv-count', len(pair_rows), 840)
    arrays = np.load(ROOT / 'experiments/results/ast_ack5_formal_statistics/bootstrap_replicates.npz')
    check('stats-npz-keys', sorted(arrays.files), sorted(['ack5-vs-ack3__fixed_case_block', 'ack5-vs-ack3__case_cluster_sensitivity', 'ack5-vs-ack4__fixed_case_block', 'ack5-vs-ack4__case_cluster_sensitivity']))
    for key in arrays.files:
        check('stats-npz-size:' + key, arrays[key].shape, (10000,))

    tree = prop['trees']['ack5']
    check('prop-status', (prop['status'], prop['full_propagation_completed']), ('passed', True))
    check('prop-suite', (tree['suite']['tests_run'], tree['suite']['passed']), (299, True))
    check('prop-c-defaults', (tree['c_build_count'], tree['all_c_builds_passed']), (8, True))
    check('prop-probes', (len(prop['default_path_probes']), tree['default_probes_passed']), (18, True))
    check('prop-frozen-anchors', prop['frozen_anchors_unchanged'], True)
    check('prop-audit', (prop_audit['status'], prop_audit['checks_passed'], prop_audit['checks_total']), ('passed', 45, 45))
    check('prop-audit-no-new-tests', prop_audit['new_tests_or_gated_writes_during_audit'], 0)
    check('prop-not-promoted', prop_audit['ack5_promoted'], False)
    check('prop-real-null', prop_audit['real_agent_results'], None)
    with zipfile.ZipFile(ROOT / 'experiments/results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip') as z:
        check('prop-zip-members', len(z.namelist()), 233)
        check('prop-zip-read', z.testzip(), None)

    cold_base = 'experiments/results/ast_ack5_cold_reproduction/'
    cold1 = load(cold_base + 'attempt01/COLD_REPRODUCTION_REPORT.json')
    cold1_inventory = load(cold_base + 'attempt01/FAILURE_INVENTORY.json')
    cold2 = load(cold_base + 'attempt02/COLD_REPRODUCTION_REPORT.json')
    cold3 = load(cold_base + 'attempt03/COLD_REPRODUCTION_REPORT.json')
    cold4 = load(cold_base + 'attempt04/COLD_REPRODUCTION_REPORT.json')
    cold5_copy = load(cold_base + 'attempt05/COLD_REPRODUCTION_REPORT.json')
    cold5 = load(cold_base + 'attempt05/RERUN_REPORT.json')
    targeted = load(cold_base + 'attempt04/targeted_recheck/TARGETED_RECHECK.json')
    recovery = load(cold_base + 'attempt05/COLD03_RECOVERY.json')
    cold_audit = load(cold_base + 'INDEPENDENT_AUDIT.json')
    cold_final_audit = load(cold_base + 'FINAL_INDEPENDENT_AUDIT.json')
    check('cold01-source-only-terminal', (cold1['suite']['tests_run'], cold1['suite']['failed_markers'], cold1['self_contained_cold_reproduction_claimed']), (233, 51, False))
    check('cold01-discovery-gap', cold1_inventory['missing_required_tests'], 66)
    check('cold01-builds-probes', (len(cold1['c_rebuilds']), cold1['default_probes_passed']), (8, True))
    check('cold02-stopped-before-tests', ('suite' not in cold2, 'copy hash mismatch experiments/cfs/symbol/symbol_diff.py' in cold2['error']), (True, True))
    check('cold03-two-workspace-errors', (cold3['suite']['tests_run'], cold3['suite']['failed_markers']), (299, 2))
    check('cold04-one-live-adapter-failure', (cold4['suite']['tests_run'], cold4['suite']['failed_markers']), (299, 1))
    check('cold-targeted-three-without-erasure', (targeted['passed_runs'], targeted['total_runs'], cold4['suite']['failed_markers']), (3, 3, 1))
    check('cold05-enospc-before-suite', ('suite' not in cold5_copy, 'No space left on device' in cold5_copy['error']), (True, True))
    check('cold03-recovery-exact', (recovery['status'], recovery['exact_rebuilds'], recovery['hash_anchor_replacement_count'], len(recovery['changed_files'])), ('passed', 8, 20, 7))
    check('cold05-final-299', (cold5['status'], cold5['suite']['tests_run'], cold5['suite']['failed_markers'], cold5['final_cold_reproduction_passed']), ('passed', 299, 0, True))
    check('cold05-fixture-and-anchor-integrity', (cold5['fixture_alias_files'], cold5['fixture_alias_unchanged'], cold5['frozen_anchors_unchanged']), (132262, True, True))
    check('cold05-scope', (cold5['source_only_self_contained_claimed'], cold5['ack5_promoted'], cold5['new_formal_matrix_writes'], cold5['real_agent_results']), (False, False, 0, None))
    check('cold-independent-81', (cold_audit['status'], cold_audit['checks_passed'], cold_audit['checks_total']), ('passed', 81, 81))
    check('cold-final-independent-32', (cold_final_audit['status'], cold_final_audit['checks_passed'], cold_final_audit['checks_total']), ('passed', 32, 32))
    final_log = (ROOT / cold_base / 'attempt05/cold-full-suite-rerun.log').read_text()
    check('cold-final-log-ok', ('Ran 299 tests in 104.732s' in final_log, bool(re.search(r'^OK$', final_log, re.M))), (True, True))

    self_base = 'experiments/results/ast_ack5_self_contained/attempt02/'
    self_build = load(self_base + 'BUILD_REPORT.json')
    self_execution = load(self_base + 'ARCHIVE_COLD_EXECUTION.json')
    self_cold = load(self_base + 'cold_run/COLD_RUN_REPORT.json')
    self_audit = load(self_base + 'INDEPENDENT_AUDIT.json')
    check('self-build-terminal', self_build['status'], 'built_pending_cold_validation')
    check('self-archive-execution', self_execution['status'], 'passed')
    check('self-fresh-cold-299', (self_cold['fresh_tree'], self_cold['archive_extraction'], self_cold['suite']['tests_run'], self_cold['suite']['failed_markers']), (True, True, 299, 0))
    check('self-cold-builds-probes', (len(self_cold['c_rebuilds']), self_cold['c_rebuilds_passed'], len(self_cold['default_probes']), self_cold['default_probes_passed']), (8, True, 3, True))
    check('self-cold-fixtures', (self_cold['fixture_alias']['files'], self_cold['fixture_alias_unchanged']), (132262, True))
    check('self-full-runtime-materialization', (self_cold['cold_fixture_materialization']['files'], self_cold['cold_fixture_materialization']['passed']), (132262, True))
    self_prior = load('experiments/results/ast_ack5_self_contained/attempt01/cold_run/COLD_RUN_REPORT.json')
    check('self-attempt01-failure-preserved', (self_prior['status'], self_prior['suite']['tests_run'], self_prior['suite']['failed_markers']), ('failed', 233, 49))
    self_prior_audit = load('experiments/results/ast_ack5_self_contained/attempt01/INDEPENDENT_FAILURE_AUDIT.json')
    check('self-attempt01-failure-audit', (self_prior_audit['status'], self_prior_audit['experiment_status']), ('passed', 'failed'))
    check('self-package-reread', (self_audit['package_reread']['payload_verified'], self_audit['package_reread']['crc_verified']), (132266, 132266))
    check('self-independent-audit', (self_audit['status'], self_audit['passed_checks'], self_audit['total_checks']), ('passed', 39, 39))
    check('self-scope', (self_cold['source_only_self_contained_claimed'], self_cold['source_plus_declared_fixtures_self_contained_claimed'], self_cold['ack5_promoted'], self_cold['real_agent_results']), (False, True, False, None))
    check('self-no-new-formal-writes', (self_build['new_formal_matrix_writes'], self_cold['new_formal_matrix_writes']), (0, 0))

    precheck = load('experiments/results/ast_ack5_candidate_precheck/attempt04/summary.json')
    precheck_audit = load('experiments/results/ast_ack5_candidate_precheck/attempt04/audit.json')
    check('precheck-118', (precheck['status'], precheck['counts']['total_acceptance_checks'], precheck['counts']['passed_acceptance_checks']), ('passed', 118, 118))
    check('precheck-434', (precheck_audit['status'], precheck_audit['checks_passed'], precheck_audit['checks_total']), ('passed', 434, 434))
    check('precheck-unchanged', precheck_audit['candidate_sha256'], 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1')
    check('precheck-no-new-writes', precheck_audit['direct_or_formal_matrix_gate_write_count'], 0)
    check('precheck-real-null', precheck_audit['real_agent_results'], None)

    failed = [c['name'] for c in checks if not c['passed']]
    report = {
        'schema': 'cmu-ack5-v55-joint-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'version': '0.55', 'status': 'passed' if not failed else 'failed',
        'checks_total': len(checks), 'checks_passed': len(checks) - len(failed),
        'failed': failed, 'pdf_sha256': sha(pdf_path), 'tex_sha256': sha(tex_path),
        'chinese_sha256': sha(chinese_path), 'visual_review_sha256': sha(visual_path),
        'build_log_sha256': sha(build_path), 'campaign_build_log_sha256': sha(campaign_build_path), 'audit_script_sha256': sha(Path(__file__)),
        'rollback_v53': {'pdf_sha256': sha(ROOT / 'paper/main_v53.pdf'), 'tex_sha256': sha(ROOT / 'paper/main_v53.tex'), 'chinese_sha256': sha(ROOT / 'experiments/results/chinese_draft_v53.md')},
        'formal_raw_sha256': sha(ROOT / 'experiments/results/ast_ack5_formal/attempt01/runs.jsonl'),
        'formal_summary_sha256': sha(ROOT / 'experiments/results/ast_ack5_formal/attempt01/summary.json'),
        'formal_audit_sha256': sha(ROOT / 'experiments/results/ast_ack5_formal/attempt01/audit.json'),
        'statistics_summary_sha256': sha(ROOT / 'experiments/results/ast_ack5_formal_statistics/analysis_summary.json'),
        'statistics_audit_sha256': sha(ROOT / 'experiments/results/ast_ack5_formal_statistics/audit.json'),
        'propagation_report_sha256': sha(ROOT / 'experiments/results/ast_source_propagation_ack5/PROPAGATION_REPORT.json'),
        'propagation_audit_sha256': sha(ROOT / 'experiments/results/ast_source_propagation_ack5/audit.json'),
        'cold_final_report_sha256': sha(ROOT / cold_base / 'attempt05/RERUN_REPORT.json'),
        'cold_final_log_sha256': sha(ROOT / cold_base / 'attempt05/cold-full-suite-rerun.log'),
        'cold_independent_audit_sha256': sha(ROOT / cold_base / 'INDEPENDENT_AUDIT.json'),
        'cold_final_independent_audit_sha256': sha(ROOT / cold_base / 'FINAL_INDEPENDENT_AUDIT.json'),
        'self_contained_zip_sha256': sha(ROOT / 'experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip'),
        'self_contained_cold_report_sha256': sha(ROOT / 'experiments/results/ast_ack5_self_contained/attempt02/cold_run/COLD_RUN_REPORT.json'),
        'self_contained_independent_audit_sha256': sha(ROOT / 'experiments/results/ast_ack5_self_contained/attempt02/INDEPENDENT_AUDIT.json'),
        'rollback_v54': {'pdf_sha256': sha(ROOT / 'paper/main_v54.pdf'), 'tex_sha256': sha(ROOT / 'paper/main_v54.tex'), 'chinese_sha256': sha(ROOT / 'experiments/results/chinese_draft_v54.md')},
        'ack5_promoted': False, 'real_agent_results': None,
        'evidence_boundary': 'Formal mechanism writes, finite-scenario analysis, isolated propagation two-tree cold reproduction and single-archive source+fixture cold reproduction; source-only/cross-platform portability, stable-tree promotion and real-Agent execution are not claimed.',
        'checks': checks,
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'checks'}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
