"""pytest 根 conftest：把 backend/ 加入 sys.path，使 test/ 下用例可 import narrative_field_8。

与 v7 的 `python backend/_smoke7.py`（脚本目录自动进 sys.path）不同，pytest 从仓库根
运行时不会自动把 backend/ 暴露给测试。这里显式插入，保持 `python -m pytest test/` 即可跑。
"""
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
