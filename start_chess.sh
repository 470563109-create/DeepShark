#!/bin/bash
# 中国象棋 AI 启动器
# 启动 Pikafish 引擎服务器并打开浏览器

cd "$(dirname "$0")"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# 杀掉旧进程
lsof -ti :8101 2>/dev/null | xargs kill -9 2>/dev/null

# 启动服务器（后台）
cd "$SCRIPT_DIR"
python3 chess_server.py &
SERVER_PID=$!

# 等待服务器就绪
for i in 1 2 3 4 5; do
    sleep 1
    if curl -s -o /dev/null -w '%{http_code}' http://localhost:8101/ 2>/dev/null | grep -q 200; then
        break
    fi
done

# 打开浏览器
open http://localhost:8101/

echo "象棋 AI 已启动！"
echo "服务器 PID: $SERVER_PID"
echo "访问 http://localhost:8101/"
echo ""
echo "按 Ctrl+C 关闭服务器"