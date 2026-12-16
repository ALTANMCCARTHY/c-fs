#!/usr/bin/env python3
"""ACK4 experimental candidate: ACK3 plus bounded indirect-return contracts.

Supported lexical exposure forms are direct names, unique simple local alias
chains, nested list/tuple and string-key dict literals, and transitive returns
from exposed nested callables. Private helpers remain implementation details.
Ambiguous/reassigned aliases, dynamic keys, calls, comprehensions, set/dict
unpacking, arbitrary higher-order runtime semantics and other languages are
outside scope. Stable and ACK1--ACK3 sources are not modified.
Exit 0=admit, 13=contract conflict, 2=parse/IO failure.
"""
from __future__ import annotations

import ast
import json
import os
import sys


CALLABLE = (ast.FunctionDef, ast.AsyncFunctionDef)


def read(path: str) -> str:
    if not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8') as f:
        return f.read()


def decorator_contract(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    return json.dumps([ast.dump(d, include_attributes=False) for d in node.decorator_list])


def callable_base(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    kind = 'async' if isinstance(node, ast.AsyncFunctionDef) else 'sync'
    return (kind + '|decorators=' + decorator_contract(node) + '|'
            + ast.dump(node.args, include_attributes=False) + '|returns=' + (
                ast.dump(node.returns, include_attributes=False) if node.returns else 'None'))


def _scope(node: ast.FunctionDef | ast.AsyncFunctionDef):
    """Collect one lexical function scope without entering nested scopes."""
    definitions = []
    returned_values = []
    bindings = {}

    class OuterScope(ast.NodeVisitor):
        def visit_FunctionDef(self, nested):
            definitions.append(nested)  # nested body is a separate scope

        def visit_AsyncFunctionDef(self, nested):
            definitions.append(nested)

        def visit_ClassDef(self, nested):
            return  # returns and assignments in a class are another scope

        def visit_Assign(self, assignment):
            # Deliberately limited to one unannotated Name = Name statement.
            if (len(assignment.targets) == 1 and isinstance(assignment.targets[0], ast.Name)
                    and isinstance(assignment.value, ast.Name)):
                bindings.setdefault(assignment.targets[0].id, []).append(assignment.value.id)
            # Do not descend: no return statement can occur in an assignment.

        def visit_Return(self, ret):
            if ret.value is not None:
                returned_values.append(ret.value)

    for statement in node.body:
        OuterScope().visit(statement)
    return definitions, returned_values, bindings


def _resolve_name(name: str, definitions_by_name: dict, bindings: dict, seen=None) -> str | None:
    """Resolve only a unique simple alias chain ending at a local nested def."""
    if name in definitions_by_name:
        return name
    targets = bindings.get(name, [])
    if len(targets) != 1:
        return None
    seen = set() if seen is None else set(seen)
    if name in seen:
        return None
    seen.add(name)
    return _resolve_name(targets[0], definitions_by_name, bindings, seen)


def _literal_occurrences(expr, prefix='$'):
    """Yield (literal-return path, Name) for the bounded literal grammar."""
    if isinstance(expr, ast.Name):
        yield prefix, expr.id
    elif isinstance(expr, (ast.List, ast.Tuple)):
        for index, element in enumerate(expr.elts):
            if not isinstance(element, ast.Starred):
                yield from _literal_occurrences(element, f'{prefix}[{index}]')
    elif isinstance(expr, ast.Dict):
        for key, value in zip(expr.keys, expr.values):
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                path = f'{prefix}[{json.dumps(key.value, ensure_ascii=False)}]'
                yield from _literal_occurrences(value, path)
    # Calls, sets, comprehensions, dynamic keys, unpacking and other expressions
    # intentionally do not produce a supported exposure claim.


def exposed_nested_contracts(node: ast.FunctionDef | ast.AsyncFunctionDef,
                             prefix: str = '$') -> list[dict]:
    """Project direct/aliased/literal-container and transitive exposures.

    Definition order is retained to preserve ACK3's treatment of duplicate
    nested definitions. Repeated occurrences of the same definition at the same
    literal path are collapsed; distinct same-name definitions remain distinct.
    """
    definitions, returned_values, bindings = _scope(node)
    definitions_by_name = {}
    for nested in definitions:
        definitions_by_name.setdefault(nested.name, []).append(nested)
    occurrences = []
    for value in returned_values:
        for path, name in _literal_occurrences(value, prefix):
            resolved = _resolve_name(name, definitions_by_name, bindings)
            if resolved is not None:
                occurrences.append((path, resolved))

    exposed = []
    for nested in definitions:
        paths = []
        for path, resolved in occurrences:
            if resolved == nested.name and path not in paths:
                paths.append(path)
        for path in paths:
            exposed.append({'name': nested.name, 'path': path,
                            'contract': callable_base(nested)})
            # Only an exposed callable's own returned descendants become public.
            exposed.extend(exposed_nested_contracts(nested, path + '->return'))
    return exposed


def callable_contract(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return (callable_base(node) + '|exposed_nested='
            + json.dumps(exposed_nested_contracts(node), ensure_ascii=False, separators=(',', ':')))


def contracts(src: str) -> dict[str, str]:
    tree = ast.parse(src or '\n')
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, CALLABLE):
            out[node.name] = callable_contract(node)
        elif isinstance(node, ast.ClassDef):
            bases = ','.join(ast.dump(b, include_attributes=False) for b in node.bases)
            methods = {
                m.name: callable_contract(m)
                for m in node.body if isinstance(m, CALLABLE)
            }
            out[node.name] = (f'class({bases})|decorators={decorator_contract(node)}'
                              f'|methods={methods}')
    return out


def main() -> int:
    if len(sys.argv) != 4:
        print(json.dumps({'decision': 'deny', 'error': 'usage: symbol_diff_ack4.py OLD NEW SYMBOLS'}))
        return 2
    old_path, new_path, symbol_arg = sys.argv[1:]
    leased = {s for s in symbol_arg.split(',') if s and s != '*'}
    try:
        old_src, new_src = read(old_path), read(new_path)
        trace = os.environ.get('WG_SYMBOL_TRACE')
        if trace:
            import hashlib
            with open(trace, 'a', encoding='utf-8') as tf:
                tf.write(json.dumps({'old_path': old_path, 'new_path': new_path,
                                     'old_sha256': hashlib.sha256(old_src.encode()).hexdigest(),
                                     'new_sha256': hashlib.sha256(new_src.encode()).hexdigest(),
                                     'new_preview': new_src[:160]}, ensure_ascii=False) + '\n')
        old, new = contracts(old_src), contracts(new_src)
        changed = sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))
        conflicts = sorted(leased & set(changed))
        result = {'decision': 'deny' if conflicts else 'admit', 'changed_symbols': changed,
                  'conflicts': conflicts, 'leased_symbols': sorted(leased),
                  'candidate': 'ACK4_ACK3_plus_bounded_indirect_and_transitive_returns_unpromoted'}
        print(json.dumps(result, ensure_ascii=False))
        return 13 if conflicts else 0
    except Exception as exc:
        print(json.dumps({'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}',
                          'leased_symbols': sorted(leased),
                          'candidate': 'ACK4_ACK3_plus_bounded_indirect_and_transitive_returns_unpromoted'}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
