"""启动 AiNPC Gradio 交互界面。在仓库根目录运行。

用法：
    python backend/run_npc.py

依赖：
    pip install gradio （其余见 backend/narrative_field_8/__init__.py）
"""
import warnings

# 过滤 gradio/starlette 版本兼容告警（HTTP_422 改名），无功能影响
warnings.filterwarnings("ignore", category=DeprecationWarning, module="starlette.*")
warnings.filterwarnings("ignore", message=".*HTTP_422_UNPROCESSABLE_ENTITY.*")

from narrative_field_8.interactive import launch

if __name__ == "__main__":
    launch()
