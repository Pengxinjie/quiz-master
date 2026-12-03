#!/usr/bin/env bash
# 一键启动：默认单端口（8000）同时提供 API 与前端页面
#   ./start.sh          生产模式（后端托管 frontend/dist）
#   ./start.sh dev      开发模式（后端 8000 + vite 5173，前端热更新）
set -euo pipefail
cd "$(dirname "$0")"

PORT="${QB_PORT:-8000}"
MODE="${1:-prod}"

# 定位 node（本机可能未加入 PATH）
find_node() {
  if command -v node >/dev/null 2>&1; then command -v node; return; fi
  for p in "$HOME/.workbuddy/binaries/node/versions"/*/bin/node \
           /opt/homebrew/bin/node /usr/local/bin/node; do
    [ -x "$p" ] && { echo "$p"; return; }
  done
}

if [ ! -f frontend/dist/index.html ]; then
  NODE_BIN="$(find_node || true)"
  if [ -z "${NODE_BIN:-}" ]; then
    echo "未找到 Node.js，无法构建前端。请安装 Node 18+ 后执行：cd frontend && npm install && npm run build"
    exit 1
  fi
  export PATH="$(dirname "$NODE_BIN"):$PATH"
  echo "==> 首次运行：安装依赖并构建前端"
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

if [ "$MODE" = "dev" ]; then
  NODE_BIN="$(find_node || true)"
  if [ -z "${NODE_BIN:-}" ]; then
    echo "开发模式需要 Node.js"; exit 1
  fi
  export PATH="$(dirname "$NODE_BIN"):$PATH"
  echo "==> 后端 http://127.0.0.1:$PORT  前端 http://127.0.0.1:5173"
  (cd backend && python3 -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --reload &) 
  cd frontend && exec npm run dev
fi

echo "==> 智能刷题系统启动中：http://127.0.0.1:$PORT"
echo "    接口文档：http://127.0.0.1:$PORT/docs"
cd backend && exec python3 -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
