#!/usr/bin/env python3
"""ACK5 boundary classification and small real-write probe.

The static classifier is an algorithm-level boundary analysis. Real writes use
only the frozen ACK3/ACK4 differs and the stable LD_PRELOAD gate. No ACK5
candidate is created and no formal matrix is rerun. Unknown runtime semantics
are recorded as unknown, never converted into missed/false-refusal counts.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))
from pipeline.symbol_gate import SYMBOL_DIFF, SYMBOL_SO, _fresh, _lease, _release  # noqa: E402

ACK3_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'
ACK4_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'
ARMS = {'ack3': ACK3_DIFF, 'ack4': ACK4_DIFF}
SEED = 2026120925


def case(name, before, after, expected, boundary, predicted_ack4,
         required=(), outside=True, symbol='api', family='boundary'):
    return {
        'name': name, 'symbol': symbol, 'before': before, 'after': after,
        'expected': expected, 'boundary': boundary,
        'predicted_ack4_decision': predicted_ack4,
        'required_labels': list(required), 'outside_ack4_documented_scope': outside,
        'family': family,
    }


F = 'def api(a, b):\n    return a + b\n'
RETURNED = '''def api():
    def inner(x):
        return x
    return inner
'''
DYNAMIC = '''def api():
    def inner(x):
        return x
    return {key: inner}
'''
CONSTANT_KEY = '''def api():
    def inner(x):
        return x
    key = 'fn'
    return {key: inner}
'''
REPEATED = '''def api():
    def inner(x):
        return x
    alias = inner
    alias = inner
    return alias
'''
ALIASED = '''def api():
    def inner(x):
        return x
    alias = inner
    return alias
'''
AMBIGUOUS = '''def api(flag):
    def first(x):
        return x
    def second(x):
        return x
    alias = first
    if flag:
        alias = second
    return alias
'''
IDENTITY = '''def api():
    def inner(x):
        return x
    def identity(value):
        return value
    return identity(inner)
'''
OPAQUE_CALL = IDENTITY.replace('identity(inner)', 'wrapper(inner)')
SET_RETURN = RETURNED.replace('return inner', 'return {inner}')
SET_STAR = RETURNED.replace('return inner', 'return {*prefix, inner}')
LIST_STAR_TAIL = RETURNED.replace('return inner', 'return [*prefix, inner]')
LIST_STAR_MIDDLE = RETURNED.replace('return inner', 'return [*prefix, inner, *suffix]')
LIST_STAR_HEAD = RETURNED.replace('return inner', 'return [inner, *prefix]')
TUPLE_STAR_HEAD = RETURNED.replace('return inner', 'return (inner, *prefix)')
DICT_POST = RETURNED.replace('return inner', "return {**mapping, 'fn': inner}")
DICT_PRE = RETURNED.replace('return inner', "return {'fn': inner, **mapping}")


def add_param(src, name='inner'):
    return src.replace(f'def {name}(x):', f'def {name}(x, y):')


def body_only(src):
    return src.replace('return x\n', 'return x + 0\n')


CASES = [
    case('function-body-only', F, 'def api(a, b):\n    return b + a\n', 'admit',
         'current_covered_control', 'admit', outside=False, family='compatible'),
    case('direct-returned-added-parameter', RETURNED, add_param(RETURNED), 'deny',
         'current_covered_control', 'deny', ['direct_definition'], outside=False,
         family='direct_control'),
    case('dynamic-key-body-only', DYNAMIC, body_only(DYNAMIC), 'admit',
         'candidate_dynamic_key_membership', 'admit', ['dynamic_dict_key']),
    case('dynamic-key-added-parameter', DYNAMIC, add_param(DYNAMIC), 'deny',
         'candidate_dynamic_key_membership', 'admit', ['dynamic_dict_key']),
    case('dynamic-key-exposure-added', DYNAMIC.replace('return {key: inner}', 'return {}'),
         DYNAMIC, 'deny', 'candidate_dynamic_key_membership', 'admit', ['dynamic_dict_key']),
    case('constant-key-alias-added-parameter', CONSTANT_KEY, add_param(CONSTANT_KEY), 'deny',
         'candidate_constant_key_alias', 'admit', ['constant_key_alias']),
    case('constant-key-alias-to-literal', CONSTANT_KEY,
         CONSTANT_KEY.replace("    key = 'fn'\n", '').replace('return {key: inner}', "return {'fn': inner}"),
         'admit', 'candidate_constant_key_alias', 'deny', ['constant_key_alias', 'dict_literal_key']),
    case('repeated-same-target-body-only', REPEATED, body_only(REPEATED), 'admit',
         'candidate_repeated_same_target', 'admit', ['repeated_same_target']),
    case('repeated-same-target-added-parameter', REPEATED, add_param(REPEATED), 'deny',
         'candidate_repeated_same_target', 'admit', ['repeated_same_target']),
    case('alias-to-repeated-same-target', ALIASED, REPEATED, 'admit',
         'candidate_repeated_same_target', 'deny', ['unique_alias', 'repeated_same_target']),
    case('ambiguous-distinct-alias-added-parameter', AMBIGUOUS, add_param(AMBIGUOUS, 'first'),
         'unknown', 'residual_ambiguous_alias', 'admit', ['ambiguous_alias']),
    case('identity-call-body-only', IDENTITY, body_only(IDENTITY), 'admit',
         'candidate_transparent_identity_call', 'admit', ['transparent_identity_call']),
    case('identity-call-added-parameter', IDENTITY, add_param(IDENTITY), 'deny',
         'candidate_transparent_identity_call', 'admit', ['transparent_identity_call']),
    case('identity-call-exposure-removed', IDENTITY,
         IDENTITY.replace('return identity(inner)', 'return identity(None)'), 'deny',
         'candidate_transparent_identity_call', 'admit', ['transparent_identity_call']),
    case('identity-call-to-direct', IDENTITY, IDENTITY.replace('return identity(inner)', 'return inner'),
         'admit', 'candidate_transparent_identity_call', 'deny',
         ['transparent_identity_call', 'direct_definition']),
    case('opaque-call-added-parameter', OPAQUE_CALL, add_param(OPAQUE_CALL), 'unknown',
         'residual_opaque_call', 'admit', ['opaque_call']),
    case('set-body-only', SET_RETURN, body_only(SET_RETURN), 'admit',
         'candidate_set_membership', 'admit', ['set_literal']),
    case('set-added-parameter', SET_RETURN, add_param(SET_RETURN), 'deny',
         'candidate_set_membership', 'admit', ['set_literal']),
    case('direct-to-set-same-target', RETURNED, SET_RETURN, 'admit',
         'candidate_set_membership', 'deny', ['direct_definition', 'set_literal']),
    case('set-to-direct-same-target', SET_RETURN, RETURNED, 'admit',
         'candidate_set_membership', 'deny', ['set_literal', 'direct_definition']),
    case('set-duplicate-layout-only', SET_RETURN, SET_RETURN.replace('{inner}', '{inner, inner}'),
         'admit', 'candidate_set_membership', 'admit', ['set_literal']),
    case('set-star-body-only', SET_STAR, body_only(SET_STAR), 'admit',
         'candidate_set_membership_with_unpack', 'admit', ['set_literal', 'set_unpack']),
    case('set-star-added-parameter', SET_STAR, add_param(SET_STAR), 'deny',
         'candidate_set_membership_with_unpack', 'admit', ['set_literal', 'set_unpack']),
    case('list-star-tail-body-only', LIST_STAR_TAIL, body_only(LIST_STAR_TAIL), 'admit',
         'review_unpack_tail_from_end', 'admit', ['sequence_unpack_tail']),
    case('list-star-tail-added-parameter', LIST_STAR_TAIL, add_param(LIST_STAR_TAIL), 'deny',
         'review_unpack_tail_from_end', 'deny', ['sequence_unpack_tail']),
    case('list-star-tail-exposure-removed', LIST_STAR_TAIL,
         LIST_STAR_TAIL.replace('[*prefix, inner]', '[*prefix]'), 'deny',
         'review_unpack_tail_from_end', 'deny', ['sequence_unpack_tail']),
    case('tuple-star-head-added-parameter', TUPLE_STAR_HEAD, add_param(TUPLE_STAR_HEAD), 'deny',
         'review_unpack_head_from_start', 'deny', ['sequence_unpack_head']),
    case('list-star-middle-added-parameter', LIST_STAR_MIDDLE, add_param(LIST_STAR_MIDDLE), 'deny',
         'review_unpack_membership_only', 'deny', ['sequence_unpack_membership']),
    case('list-star-tail-to-head-layout', LIST_STAR_TAIL, LIST_STAR_HEAD, 'unknown',
         'residual_unpack_position', 'deny', ['sequence_unpack_tail', 'sequence_unpack_head']),
    case('dict-post-unpack-body-only', DICT_POST, body_only(DICT_POST), 'admit',
         'review_dict_post_unpack_guaranteed', 'admit', ['dict_post_unpack']),
    case('dict-post-unpack-added-parameter', DICT_POST, add_param(DICT_POST), 'deny',
         'review_dict_post_unpack_guaranteed', 'deny', ['dict_post_unpack']),
    case('dict-pre-unpack-added-parameter', DICT_PRE, add_param(DICT_PRE), 'unknown',
         'residual_dict_pre_unpack_override', 'deny', ['dict_pre_unpack']),
    case('dict-unpack-layout-only', DICT_POST, DICT_PRE, 'unknown',
         'residual_dict_pre_unpack_override', 'admit', ['dict_post_unpack', 'dict_pre_unpack']),
    case('unleased-set-added-parameter', SET_RETURN, add_param(SET_RETURN), 'admit',
         'unleased_control', 'admit', ['set_literal'], outside=False,
         symbol='other', family='unleased_control'),
    case('parse-error-fails-closed', F, 'def api(:\n', 'deny',
         'parse_failure_control', 'deny', ['parse_error'], outside=False,
         family='parse_failure'),
]

IMMUTABLE_ANCHORS = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'experiments/cfs/symbol/symbol_diff_ack4.py': '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
    'experiments/cfs/symbol/writegate_symbol.so': '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/ast_nested_factory_ack3/runs.jsonl': '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a',
    'experiments/results/ast_indirect_return_ack4/runs.jsonl': '4551b291d26e04a94bcb24ebfc21667dc73928e3c21aac9abeb8a41068d658cd',
    'paper/main.pdf': '83618585d3f9ad7e7ae203819b069754e222b10e895dba339fe3ebe58206fc52',
    'paper/main.tex': 'c25e9eede02b388f86dd2ebfc13d6425a1c17f674e972455a11294193671e638',
    '论文初稿_零配合多Agent写时协调.md': '322cd1d8e6aca1208d596d6c2e1eedd28b835681c862fa4105c83dd476a2c645',
}


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_text(text):
    return sha_bytes(text.encode())


def sha_file(path):
    return sha_bytes(Path(path).read_bytes())


def _function_scope(src, symbol):
    tree = ast.parse(src or '\n')
    outer = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.name == symbol), None)
    if outer is None:
        return {'labels': ['symbol_absent'], 'returns': 0, 'definitions': 0}
    definitions, returned, aliases, constants = [], [], {}, {}

    class Scope(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            definitions.append(node)

        def visit_AsyncFunctionDef(self, node):
            definitions.append(node)

        def visit_ClassDef(self, node):
            return

        def visit_Assign(self, node):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                target = node.targets[0].id
                if isinstance(node.value, ast.Name):
                    aliases.setdefault(target, []).append(node.value.id)
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    constants.setdefault(target, []).append(node.value.value)

        def visit_Return(self, node):
            if node.value is not None:
                returned.append(node.value)

    for statement in outer.body:
        Scope().visit(statement)
    by_name = {}
    for node in definitions:
        by_name.setdefault(node.name, []).append(node)
    identity = set()
    for name, nodes in by_name.items():
        if len(nodes) != 1:
            continue
        node = nodes[0]
        a = node.args
        if (isinstance(node, ast.FunctionDef) and not node.decorator_list
                and len(a.args) == 1 and not a.posonlyargs and not a.kwonlyargs
                and not a.vararg and not a.kwarg and not a.defaults and len(node.body) == 1
                and isinstance(node.body[0], ast.Return)
                and isinstance(node.body[0].value, ast.Name)
                and node.body[0].value.id == a.args[0].arg):
            identity.add(name)
    labels, returned_count = [], len(returned)

    def resolve(name, seen=None):
        if name in by_name:
            labels.append('direct_definition' if len(by_name[name]) == 1 else 'duplicate_definition')
            return
        targets = aliases.get(name, [])
        if not targets:
            labels.append('unresolved_name')
            return
        if len(set(targets)) > 1:
            labels.append('ambiguous_alias')
            return
        labels.append('unique_alias' if len(targets) == 1 else 'repeated_same_target')
        seen = set() if seen is None else set(seen)
        if name in seen:
            labels.append('alias_cycle')
            return
        seen.add(name)
        resolve(targets[0], seen)

    def walk(expr):
        if isinstance(expr, ast.Name):
            resolve(expr.id)
        elif isinstance(expr, (ast.List, ast.Tuple)):
            starred = [i for i, e in enumerate(expr.elts) if isinstance(e, ast.Starred)]
            if not starred:
                labels.append('bounded_sequence')
            elif starred == [0]:
                labels.append('sequence_unpack_tail')
            elif starred == [len(expr.elts) - 1]:
                labels.append('sequence_unpack_head')
            else:
                labels.append('sequence_unpack_membership')
            for element in expr.elts:
                if not isinstance(element, ast.Starred):
                    walk(element)
        elif isinstance(expr, ast.Set):
            labels.append('set_literal')
            if any(isinstance(e, ast.Starred) for e in expr.elts):
                labels.append('set_unpack')
            for element in expr.elts:
                if not isinstance(element, ast.Starred):
                    walk(element)
        elif isinstance(expr, ast.Dict):
            seen_unpack = False
            for key, value in zip(expr.keys, expr.values):
                if key is None:
                    seen_unpack = True
                    labels.append('dict_unpack')
                    continue
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    labels.append('dict_literal_key')
                    labels.append('dict_post_unpack' if seen_unpack else 'dict_pre_unpack'
                                  if any(k is None for k in expr.keys) else 'dict_no_unpack')
                elif isinstance(key, ast.Name) and len(constants.get(key.id, [])) == 1:
                    labels.append('constant_key_alias')
                else:
                    labels.append('dynamic_dict_key')
                walk(value)
        elif isinstance(expr, ast.Call):
            if (isinstance(expr.func, ast.Name) and expr.func.id in identity
                    and len(expr.args) == 1 and not expr.keywords):
                labels.append('transparent_identity_call')
                walk(expr.args[0])
            else:
                labels.append('opaque_call')
        else:
            labels.append('other_expression')

    for value in returned:
        walk(value)
    return {'labels': sorted(set(labels)), 'returns': returned_count,
            'definitions': len(definitions), 'identity_wrappers': sorted(identity)}


def classify(src, symbol):
    try:
        return _function_scope(src, symbol)
    except SyntaxError as exc:
        return {'labels': ['parse_error'], 'error': f'SyntaxError: {exc.msg}',
                'returns': 0, 'definitions': 0}


def schedule(cases, seed):
    rng = random.Random(seed)
    shuffled = list(cases)
    rng.shuffle(shuffled)
    result = []
    for index, c in enumerate(shuffled):
        arms = list(ARMS)
        rng.shuffle(arms)
        result.append({'pair_index': index, 'case': c['name'], 'arms': arms})
    return result


def gate_env(work, differ):
    return dict(os.environ, WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
                WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
                WG_SYMBOL_DIFF=str(differ), LD_PRELOAD=str(SYMBOL_SO))


def direct_run(differ, before, after, symbol, work):
    old, new = work / 'direct_old.py', work / 'direct_new.py'
    old.write_text(before, encoding='utf-8')
    new.write_text(after, encoding='utf-8')
    proc = subprocess.run([sys.executable, str(differ), str(old), str(new), symbol],
                          capture_output=True, text=True, cwd=work, timeout=30)
    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        payload = {'unparsed_stdout': proc.stdout}
    return proc, payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    immutable_before = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_ANCHORS}
    if immutable_before != IMMUTABLE_ANCHORS:
        raise SystemExit('immutable anchor mismatch; refusing to start')
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    sched = schedule(CASES, SEED)
    plan = {
        'schema': 'ack5-decidable-boundary-probe-plan-v1', 'created_at': now(),
        'mode': 'development_boundary_probe', 'seed': SEED, 'repetitions_per_case_arm': 1,
        'arms': {k: str(v) for k, v in ARMS.items()}, 'gate': str(SYMBOL_SO),
        'cases': CASES, 'schedule': sched,
        'planned_real_gated_writes': len(CASES) * len(ARMS),
        'unknown_rule': 'expected=unknown rows are excluded from missed/false-refusal counts and ideal-final scoring',
        'candidate_subsets': [
            'constant string key through a unique local constant alias',
            'repeated bindings only when every binding resolves to the same unique nested definition',
            'calls only through a unique local synchronous unary identity wrapper with body return parameter',
            'explicit set members, including explicit members beside set unpacking',
            'dynamic dict keys only as membership-style possible exposure, not a known runtime key',
        ],
        'review_before_ack5': [
            'ACK4 already projects explicit sequence elements beside unpacking but uses display indices, not guaranteed runtime positions',
            'ACK4 already projects explicit dict entries beside ** unpacking; post-unpack entries are guaranteed, pre-unpack entries may be overridden',
        ],
        'excluded_from_decidable_guarantee': [
            'aliases with distinct possible targets', 'opaque or higher-order calls',
            'dict entries that a later ** mapping may override', 'unknown positions around unpacking',
            'arbitrary comprehensions, dynamic decorators, open code and other languages',
        ],
        'immutable_anchors': IMMUTABLE_ANCHORS,
        'evidence': 'static AST boundary analysis plus development real LD_PRELOAD writes; not formal ACK5, surrogate, replay, simulation or real-agent evidence',
        'ack5_preregistered': False, 'real_agent_results': None,
    }
    plan_path = out / 'BOUNDARY_PLAN.json'
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    static_rows = []
    direct_dir = out / 'direct'
    direct_dir.mkdir()
    for c in CASES:
        analysis_symbol = 'api' if c['family'] == 'unleased_control' else c['symbol']
        before_features = classify(c['before'], analysis_symbol)
        after_features = classify(c['after'], analysis_symbol)
        labels = set(before_features['labels']) | set(after_features['labels'])
        case_dir = direct_dir / c['name']
        case_dir.mkdir()
        proc, payload = direct_run(ACK4_DIFF, c['before'], c['after'], c['symbol'], case_dir)
        static_rows.append({
            'case': c['name'], 'boundary': c['boundary'],
            'required_labels': c['required_labels'], 'observed_labels': sorted(labels),
            'labels_passed': set(c['required_labels']) <= labels,
            'before_features': before_features, 'after_features': after_features,
            'ack4_direct_returncode': proc.returncode,
            'ack4_direct_payload': payload, 'ack4_direct_stderr': proc.stderr,
            'predicted_ack4_decision': c['predicted_ack4_decision'],
            'ack4_prediction_passed': payload.get('decision') == c['predicted_ack4_decision'],
        })
    static = {
        'schema': 'ack5-static-boundary-analysis-v1', 'generated_at': now(),
        'cases': len(static_rows),
        'classifier_checks_passed': sum(r['labels_passed'] for r in static_rows),
        'ack4_prediction_checks_passed': sum(r['ack4_prediction_passed'] for r in static_rows),
        'status': 'passed' if all(r['labels_passed'] and r['ack4_prediction_passed'] for r in static_rows) else 'failed',
        'rows': static_rows, 'plan_sha256': sha_file(plan_path),
        'evidence': 'algorithm-level AST classification and direct differential only; zero gated writes in this stage',
        'real_agent_results': None,
    }
    static_path = out / 'static_analysis.json'
    static_path.write_text(json.dumps(static, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if static['status'] != 'passed':
        (out / 'FAILED.txt').write_text('Static classification/prediction failed; no gated writes started.\n', encoding='utf-8')
        print(json.dumps(static, ensure_ascii=False, indent=2))
        raise SystemExit(1)

    raw_path = out / 'runs.jsonl'
    rows = []
    try:
        with raw_path.open('x', encoding='utf-8') as raw:
            for item in sched:
                c = next(c for c in CASES if c['name'] == item['case'])
                for order_index, arm in enumerate(item['arms']):
                    run_id = f"probe-{item['pair_index']:03d}-{order_index}-{arm}"
                    work = Path(_fresh(str(out / 'runs' / run_id)))
                    target, candidate = work / 'contract.py', work / 'candidate.py'
                    before, after = c['before'], c['after']
                    target.write_text(before, encoding='utf-8')
                    candidate.write_text(after, encoding='utf-8')
                    direct_dir = work / 'direct'
                    direct_dir.mkdir()
                    direct, payload = direct_run(ARMS[arm], before, after, c['symbol'], direct_dir)
                    token = _lease(str(target), symbols=c['symbol'])
                    code = f"with open({str(target)!r}, 'w', encoding='utf-8') as f:\n    f.write({after!r})"
                    started = time.perf_counter()
                    proc = subprocess.run([sys.executable, '-c', code], capture_output=True,
                                          text=True, env=gate_env(work, ARMS[arm]), cwd=work, timeout=30)
                    elapsed = time.perf_counter() - started
                    final = target.read_text(encoding='utf-8')
                    observed = ('admit' if final == after and before != after else
                                'deny' if final == before else 'unexpected')
                    known = c['expected'] in ('admit', 'deny')
                    ideal = after if c['expected'] == 'admit' else before if c['expected'] == 'deny' else None
                    row = {
                        'run_id': run_id, 'timestamp': now(), 'pair_index': item['pair_index'],
                        'order_index': order_index, 'case': c['name'], 'family': c['family'],
                        'boundary': c['boundary'], 'arm': arm, 'leased_symbol': c['symbol'],
                        'expected': c['expected'], 'semantic_scored': known,
                        'outside_ack4_documented_scope': c['outside_ack4_documented_scope'],
                        'before_sha256': sha_text(before), 'after_sha256': sha_text(after),
                        'final_sha256': sha_text(final), 'target': str(target),
                        'direct_returncode': direct.returncode, 'direct_decision': payload.get('decision'),
                        'direct_payload': payload, 'direct_stderr': direct.stderr,
                        'write_returncode': proc.returncode, 'write_stdout': proc.stdout,
                        'write_stderr': proc.stderr, 'latency_s': elapsed,
                        'reject_records': len(list((work / 'rejects').glob('*.json'))),
                        'observed_decision': observed,
                        'final_matches_ideal': final == ideal if known else None,
                        'missed_refusal': known and c['expected'] == 'deny' and final == after,
                        'false_refusal': known and c['expected'] == 'admit' and final != after,
                        'unexpected_final': final not in (before, after),
                        'direct_gate_mismatch': payload.get('decision') in ('admit', 'deny') and payload.get('decision') != observed,
                    }
                    try:
                        _release(str(target), token)
                        row['release_error'] = None
                    except Exception as exc:
                        row['release_error'] = f'{type(exc).__name__}: {exc}'
                    raw.write(json.dumps(row, ensure_ascii=False) + '\n')
                    raw.flush()
                    os.fsync(raw.fileno())
                    rows.append(row)
    except Exception:
        (out / 'FAILED.txt').write_text('Probe interrupted; partial raw JSONL is retained.\n', encoding='utf-8')
        raise

    counts = {}
    for arm in ARMS:
        ar = [r for r in rows if r['arm'] == arm]
        counts[arm] = {
            'writes': len(ar),
            'semantic_denies': sum(r['expected'] == 'deny' for r in ar),
            'semantic_admits': sum(r['expected'] == 'admit' for r in ar),
            'semantic_unknown': sum(r['expected'] == 'unknown' for r in ar),
            'missed_refusals': sum(r['missed_refusal'] for r in ar),
            'false_refusals': sum(r['false_refusal'] for r in ar),
            'unexpected_final': sum(r['unexpected_final'] for r in ar),
            'direct_gate_mismatches': sum(r['direct_gate_mismatch'] for r in ar),
            'release_errors': sum(r['release_error'] is not None for r in ar),
            'parse_failures_closed': sum(r['family'] == 'parse_failure' and r['observed_decision'] == 'deny' for r in ar),
            'outside_documented_scope': sum(r['outside_ack4_documented_scope'] for r in ar),
        }
    immutable_after = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_ANCHORS}
    clean = all(not r['unexpected_final'] and not r['direct_gate_mismatch'] and r['release_error'] is None for r in rows)
    summary = {
        'schema': 'ack5-boundary-development-probe-v1', 'generated_at': now(),
        'seed': SEED, 'cases': len(CASES), 'arms': list(ARMS),
        'real_gated_writes': len(rows), 'counts': counts,
        'ack4_missed_refusal_cases': sorted({r['case'] for r in rows if r['arm'] == 'ack4' and r['missed_refusal']}),
        'ack4_false_refusal_cases': sorted({r['case'] for r in rows if r['arm'] == 'ack4' and r['false_refusal']}),
        'ack4_unknown_observations': {r['case']: r['observed_decision'] for r in rows if r['arm'] == 'ack4' and r['expected'] == 'unknown'},
        'probe_execution_clean': clean,
        'recommendation': 'proceed_to_bounded_ACK5_development_not_formal_preregistration' if clean else 'hold_and_repair_probe',
        'recommended_ack5_boundary': plan['candidate_subsets'],
        'required_ack5_design_corrections': plan['review_before_ack5'],
        'excluded_from_decidable_guarantee': plan['excluded_from_decidable_guarantee'],
        'source_hashes': {
            'runner': sha_file(Path(__file__)), 'ack3_diff': sha_file(ACK3_DIFF),
            'ack4_diff': sha_file(ACK4_DIFF), 'stable_gate': sha_file(SYMBOL_SO),
            'plan': sha_file(plan_path), 'static_analysis': sha_file(static_path), 'raw': sha_file(raw_path),
        },
        'immutable_anchors_before': immutable_before, 'immutable_anchors_after': immutable_after,
        'frozen_anchors_unchanged': immutable_before == immutable_after == IMMUTABLE_ANCHORS,
        'shadow_leftovers': [str(p) for p in out.rglob('*') if '.cfs-shadow-' in p.name],
        'versions': {'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver()},
        'statistical_scope': 'one seeded development block; no inferential significance or independent-task claim',
        'evidence': plan['evidence'], 'new_formal_matrix': False, 'ack5_preregistered': False,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
        'real_agent_results': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
                               'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
