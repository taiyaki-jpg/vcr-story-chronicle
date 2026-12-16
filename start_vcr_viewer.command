#!/bin/bash
cd "$(dirname "$0")"

PORT=8765
URL="http://localhost:${PORT}/index.html"

echo "================================================"
echo "  VCR STORY Chronicle ローカルサーバー起動中..."
echo "  URL: ${URL}"
echo "  終了するときは Ctrl+C またはこのウィンドウを閉じてください"
echo "================================================"
echo ""

(sleep 1 && open "${URL}") &
python3 tools/live_radar_server.py --port "${PORT}"
