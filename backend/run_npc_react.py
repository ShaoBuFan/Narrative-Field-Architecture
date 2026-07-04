"""启动 AiNPC React 版后端（FastAPI + uvicorn）。在仓库根目录运行。

用法：
    python backend/run_npc_react.py            # 后端 :8000
    cd frontend && npm run dev                 # 前端 :5173（开发，代理 /api → :8000）

生产：先 cd frontend && npm run build，再 python backend/run_npc_react.py，访问 :8000。
"""
import uvicorn
from narrative_field_8.server import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
