#!/usr/bin/env python3
"""模拟 Agent 的单次写入。打印 ADMITTED 或 REJECTED + errno。"""
import errno
import os
import sys

path, content_file = sys.argv[1], sys.argv[2]
content = open(content_file, encoding='utf-8').read()
try:
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f'ADMITTED {path}')
except OSError as e:
    print(f'REJECTED {path} errno={e.errno}({errno.errorcode.get(e.errno, "?")})')
    sys.exit(13)
