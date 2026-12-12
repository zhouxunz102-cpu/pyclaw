"""`python -m pyclaw` 的入口。

单独一个文件是为了让 `python -m pyclaw` 与 `python pyclaw/__main__.py` 都工作，
同时保证 `pyclaw/__init__.py` 保持轻量（不 import 整个运行时）。
"""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
