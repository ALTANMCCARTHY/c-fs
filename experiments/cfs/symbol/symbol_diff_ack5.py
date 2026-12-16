#!/usr/bin/env python3
"""ACK5 experimental candidate: bounded decidable lexical exposures.

This unpromoted precheck adds only five audited subsets to ACK4: unique local
constant-string dict-key aliases, repeated aliases resolving to one nested def,
unique local synchronous unary identity calls, explicit set/starred-set members,
and final dynamic dict-key membership exposures. Sequence positions are counted
from the front before the first star and from the back after the last star;
positions between stars use membership rather than a source-display index.
Dict entries that a later unpack, dynamic key or duplicate known key may override
are not projected as guaranteed exposures. Ambiguous aliases, opaque calls,
comprehensions, arbitrary higher-order semantics and other languages stay outside
scope. Stable and ACK1--ACK4 sources are not modified.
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
    key_bindings = {}

    class OuterScope(ast.NodeVisitor):
        def visit_FunctionDef(self, nested):
            definitions.append(nested)  # nested body is a separate scope

        def visit_AsyncFunctionDef(self, nested):
            definitions.append(nested)

        def visit_ClassDef(self, nested):
            return  # returns and assignments in a class are another scope

        def visit_Assign(self, assignment):
            # Deliberately limited to one unannotated simple-name target.
            if len(assignment.targets) == 1 and isinstance(assignment.targets[0], ast.Name):
                target = assignment.targets[0].id
                if isinstance(assignment.value, ast.Name):
                    bindings.setdefault(target, []).append(assignment.value.id)
                elif (isinstance(assignment.value, ast.Constant)
                      and isinstance(assignment.value.value, str)):
                    key_bindings.setdefault(target, []).append(assignment.value.value)
            # Do not descend: no return statement can occur in an assignment.

        def visit_Return(self, ret):
            if ret.value is not None:
                returned_values.append(ret.value)

    for statement in node.body:
        OuterScope().visit(statement)
    return definitions, returned_values, bindings, key_bindings


def _resolve_name(name: str, definitions_by_name: dict, bindings: dict, seen=None) -> str | None:
    """Resolve bindings only when every branch reaches one nested definition."""
    if name in definitions_by_name:
        return name
    targets = bindings.get(name, [])
    if not targets:
        return None
    seen = set() if seen is None else set(seen)
    if name in seen:
        return None
    seen.add(name)
    resolved = {_resolve_name(target, definitions_by_name, bindings, seen)
                for target in targets}
    if len(resolved) != 1:
        return None
    target = next(iter(resolved))
    return target if target is not None else None


def _identity_wrapper_names(definitions_by_name: dict) -> set[str]:
    """Return unique undecorated ``def f(x): return x`` definitions only."""
    names = set()
    for name, nodes in definitions_by_name.items():
        if len(nodes) != 1:
            continue
        node = nodes[0]
        if not isinstance(node, ast.FunctionDef) or node.decorator_list or len(node.body) != 1:
            continue
        args = node.args
        if (args.posonlyargs or len(args.args) != 1 or args.vararg is not None
                or args.kwonlyargs or args.kwarg is not None or args.defaults
                or any(default is not None for default in args.kw_defaults)):
            continue
        ret = node.body[0]
        if (isinstance(ret, ast.Return) and isinstance(ret.value, ast.Name)
                and ret.value.id == args.args[0].arg):
            names.add(name)
    return names


def _known_dict_key(key, key_aliases: dict) -> str | None:
    if isinstance(key, ast.Constant) and isinstance(key.value, str):
        return key.value
    if isinstance(key, ast.Name):
        values = key_aliases.get(key.id, [])
        if len(values) == 1:
            return values[0]
    return None


def _literal_occurrences(expr, prefix='$', key_aliases=None, identity_wrappers=None):
    """Yield (exposure path, Name) for the decidable lexical grammar."""
    key_aliases = {} if key_aliases is None else key_aliases
    identity_wrappers = set() if identity_wrappers is None else identity_wrappers
    recursive = lambda node, path: _literal_occurrences(
        node, path, key_aliases=key_aliases, identity_wrappers=identity_wrappers)
    if isinstance(expr, ast.Name):
        yield prefix, expr.id
    elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
          and expr.func.id in identity_wrappers and len(expr.args) == 1
          and not expr.keywords and not isinstance(expr.args[0], ast.Starred)):
        # The wrapper itself is private; only its argument becomes exposed.
        yield from recursive(expr.args[0], prefix)
    elif isinstance(expr, (ast.List, ast.Tuple)):
        stars = [index for index, element in enumerate(expr.elts)
                 if isinstance(element, ast.Starred)]
        for index, element in enumerate(expr.elts):
            if isinstance(element, ast.Starred):
                continue
            if not stars or index < stars[0]:
                path = f'{prefix}[{index}]'
            elif index > stars[-1]:
                path = f'{prefix}[{index - len(expr.elts)}]'
            else:
                path = f'{prefix}[?]'
            yield from recursive(element, path)
    elif isinstance(expr, ast.Set):
        # Set membership is intentionally path-transparent, including direct/set
        # equivalence. Unpacked members have unknown content and are not projected.
        for element in expr.elts:
            if not isinstance(element, ast.Starred):
                yield from recursive(element, prefix)
    elif isinstance(expr, ast.Dict):
        known = [_known_dict_key(key, key_aliases) for key in expr.keys]
        last_unpack = max((index for index, key in enumerate(expr.keys) if key is None),
                          default=-1)
        for index, (key, value) in enumerate(zip(expr.keys, expr.values)):
            if key is None:
                continue
            key_text = known[index]
            if key_text is not None:
                if index < last_unpack:
                    continue
                # A later unknown or duplicate key may overwrite this entry.
                if any(later is None for later in known[index + 1:]):
                    continue
                if any(later == key_text for later in known[index + 1:]):
                    continue
                path = f'{prefix}[{json.dumps(key_text, ensure_ascii=False)}]'
                yield from recursive(value, path)
            elif index == len(expr.keys) - 1:
                # A final dynamic entry cannot be overwritten by a later entry;
                # its value is a membership exposure, not a known runtime key.
                yield from recursive(value, f'{prefix}[?]')
    # Opaque calls, comprehensions and other expressions intentionally produce no
    # supported exposure claim; syntax/parse failures remain fail-closed upstream.


def exposed_nested_contracts(node: ast.FunctionDef | ast.AsyncFunctionDef,
                             prefix: str = '$') -> list[dict]:
    """Project direct/aliased/literal-container and transitive exposures.

    Definition order is retained to preserve ACK3's treatment of duplicate
    nested definitions. Repeated occurrences of the same definition at the same
    literal path are collapsed; distinct same-name definitions remain distinct.
    """
    definitions, returned_values, bindings, key_bindings = _scope(node)
    definitions_by_name = {}
    for nested in definitions:
        definitions_by_name.setdefault(nested.name, []).append(nested)
    identity_wrappers = _identity_wrapper_names(definitions_by_name)
    occurrences = []
    for value in returned_values:
        for path, name in _literal_occurrences(
                value, prefix, key_aliases=key_bindings, identity_wrappers=identity_wrappers):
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
        print(json.dumps({'decision': 'deny', 'error': 'usage: symbol_diff_ack5.py OLD NEW SYMBOLS'}))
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
                  'candidate': 'ACK5_bounded_decidable_lexical_exposure_unpromoted'}
        print(json.dumps(result, ensure_ascii=False))
        return 13 if conflicts else 0
    except Exception as exc:
        print(json.dumps({'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}',
                          'leased_symbols': sorted(leased),
                          'candidate': 'ACK5_bounded_decidable_lexical_exposure_unpromoted'}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
