#!/usr/bin/env bash
# 在 WSL 里开公网隧道，把 Windows 上的知识库暴露到手机可访问的 https 地址。
#
# 用法（在 WSL 里）：
#   bash /mnt/d/studyallin/StudySystem/scripts/tunnel.sh
#
# 前提：Windows 上的服务要以 0.0.0.0 启动，否则 WSL 连不进去：
#   .venv/Scripts/python.exe run_ui.py --host 0.0.0.0 --port 8600
#
# 隧道优先级：ngrok（域名固定） > cloudflared（域名会变） > localhost.run（会变且限速）
set -u

PORT="${PORT:-8600}"
HOST_IP="$(ip route show default | awk '{print $3}')"
NGROK="$HOME/.local/bin/ngrok"
CF="$HOME/.local/bin/cloudflared"
NGROK_CONF="$HOME/.config/ngrok/ngrok.yml"

echo "Windows 主机: $HOST_IP:$PORT"
if ! curl -sf --max-time 5 "http://$HOST_IP:$PORT/api/health" >/dev/null; then
  echo "!! 连不上 http://$HOST_IP:$PORT —— 先在 Windows 上跑："
  echo "   .venv/Scripts/python.exe run_ui.py --host 0.0.0.0 --port $PORT"
  exit 1
fi
echo "服务在线，开始建隧道…"

# 首选 ngrok：用账号自带的固定域名，重启隧道地址不变
if [ -x "$NGROK" ] && grep -q 'authtoken' "$NGROK_CONF" 2>/dev/null; then
  echo "（使用 ngrok，域名固定）"
  if [ -n "${NGROK_DOMAIN:-}" ]; then
    exec "$NGROK" http "$HOST_IP:$PORT" --url "https://$NGROK_DOMAIN" --log stdout
  fi
  exec "$NGROK" http "$HOST_IP:$PORT" --log stdout
fi

if [ -x "$CF" ]; then
  echo "（使用 cloudflared，域名每次会变）"
  exec "$CF" tunnel --url "http://$HOST_IP:$PORT" --no-autoupdate --protocol http2
fi

echo "（改用 localhost.run，域名每次会变且可能被限速）"
exec ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
         -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes \
         -R "80:$HOST_IP:$PORT" nokey@localhost.run
