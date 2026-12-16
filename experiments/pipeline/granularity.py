"""Path-level vs symbol-level lease granularity.

The gate's job is to refuse *contract* conflicts, not every touch of a leased
file. This experiment measures what is gained by parsing the change instead of
locking the whole path. Decisions are produced by a real AST differ over real
Python sources; the path-level arm is exactly what the minimal C prototype does.

Evidence class: algorithm-level analysis of the admission decision (not a claim
about LLM agents).
"""
from __future__ import annotations

import ast
import json
import os

BASE = '''"""module docstring"""
CONST = 1


def api(a, b):
    """add two numbers"""
    return a + b


def _helper(x):
    return x * 2
'''

SCENARIOS = [
    # (name, new_source, expected_decision_on_leased_api)
    ('comment only', BASE + '\n# trailing comment\n', 'admit'),
    ('docstring edit', BASE.replace('add two numbers', 'sum of two operands'), 'admit'),
    ('body change, same signature', BASE.replace('return a + b', 'return b + a'), 'admit'),
    ('add private helper', BASE + '\n\ndef _other(x):\n    return x - 1\n', 'admit'),
    ('unrelated constant edit', BASE.replace('CONST = 1', 'CONST = 2'), 'admit'),
    ('signature gains parameter', BASE.replace('def api(a, b):', 'def api(a, b, c):'), 'deny'),
    ('keyword-only parameter', BASE.replace('def api(a, b):', 'def api(a, b, *, scale=1):'), 'deny'),
    ('return annotation added', BASE.replace('def api(a, b):', 'def api(a, b) -> int:'), 'deny'),
    ('function deleted', BASE.replace('def api(a, b):\n    """add two numbers"""\n    return a + b\n', ''), 'deny'),
    ('function renamed', BASE.replace('def api(a, b):', 'def api_v2(a, b):'), 'deny'),
    ('default value changed', BASE.replace('def api(a, b):', 'def api(a, b=3):'), 'deny'),
]


def contract_symbols(src: str) -> dict[str, str]:
    """Map each top-level contract symbol to a normalised signature string."""
    tree = ast.parse(src)
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = ast.dump(node.args) + '|returns=' + (ast.dump(node.returns) if node.returns else 'None')
        elif isinstance(node, ast.ClassDef):
            bases = ','.join(ast.dump(b) for b in node.bases)
            methods = {m.name: ast.dump(m.args) for m in node.body if isinstance(m, ast.FunctionDef)}
            out[node.name] = f'class({bases})|methods={methods}'
    return out


def changed_symbols(old: str, new: str) -> set[str]:
    a, b = contract_symbols(old), contract_symbols(new)
    changed = set()
    for name in set(a) | set(b):
        if a.get(name) != b.get(name):
            changed.add(name)
    return changed


def run(out_dir: str) -> dict:
    leased = {'api'}
    rows = []
    for name, new_src, expected in SCENARIOS:
        changed = changed_symbols(BASE, new_src)
        symbol_decision = 'deny' if changed & leased else 'admit'
        path_decision = 'deny'  # the minimal prototype locks the whole path
        rows.append({'scenario': name, 'expected': expected,
                     'changed_symbols': sorted(changed),
                     'path_decision': path_decision, 'symbol_decision': symbol_decision,
                     'path_correct': path_decision == expected,
                     'symbol_correct': symbol_decision == expected})

    def confusion(key: str) -> dict:
        tp = sum(1 for r in rows if r['expected'] == 'deny' and r[key] == 'deny')
        fn = sum(1 for r in rows if r['expected'] == 'deny' and r[key] != 'deny')
        fp = sum(1 for r in rows if r['expected'] == 'admit' and r[key] == 'deny')
        tn = sum(1 for r in rows if r['expected'] == 'admit' and r[key] != 'deny')
        return {'true_refusals': tp, 'missed_conflicts': fn, 'false_refusals': fp,
                'correct_admissions': tn,
                'false_refusal_rate': fp / (fp + tn) if fp + tn else None,
                'missed_conflict_rate': fn / (fn + tp) if fn + tp else None}

    summary = {'n_scenarios': len(rows), 'path_level': confusion('path_decision'),
               'symbol_level': confusion('symbol_decision'), 'rows': rows,
               'evidence': 'AST-level admission-decision analysis (no LLM involved)'}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, 'granularity.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary


if __name__ == '__main__':
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'results', 'granularity')
    s = run(out)
    print(json.dumps({k: v for k, v in s.items() if k != 'rows'}, ensure_ascii=False, indent=2))
    for r in s['rows']:
        print(f"{r['scenario']:30s} expected={r['expected']:5s} path={r['path_decision']:4s} "
              f"symbol={r['symbol_decision']:4s} changed={r['changed_symbols']}")
