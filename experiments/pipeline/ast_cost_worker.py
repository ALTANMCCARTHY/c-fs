"""Child writer for ast_cost_breakdown; emits only raw per-close measurements."""
from __future__ import annotations

import argparse
import gc
import json
import time

from .ast_cost_breakdown import make_source


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', required=True)
    ap.add_argument('--size', type=int, required=True)
    ap.add_argument('--iterations', type=int, required=True)
    ap.add_argument('--mode', choices=('compatible', 'conflict'), required=True)
    args = ap.parse_args()
    gc.disable()
    rows = []
    for i in range(args.iterations):
        content = make_source(args.size, i + 1, args.mode == 'conflict')
        error = None
        start = time.perf_counter_ns()
        try:
            with open(args.target, 'w', encoding='utf-8') as handle:
                handle.write(content)
        except OSError as exc:
            error = exc.errno
        elapsed = (time.perf_counter_ns() - start) / 1e6
        rows.append({'iteration': i, 'latency_ms': elapsed, 'errno': error,
                     'candidate_sha256': __import__('hashlib').sha256(content.encode()).hexdigest()})
    print(json.dumps({'rows': rows}, ensure_ascii=False))


if __name__ == '__main__':
    main()
