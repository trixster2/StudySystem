"""一键拉起知识库：Windows 服务 + WSL 里的 ngrok 隧道，然后打开入口页。

用法（项目根目录或任意位置）：
    .venv\\Scripts\\python.exe -X utf8 scripts\\start_all.py            # 启动并打开入口页
    .venv\\Scripts\\python.exe -X utf8 scripts\\start_all.py --no-browser  # 只启动
    .venv\\Scripts\\python.exe -X utf8 scripts\\start_all.py --stop        # 全部停止

已在运行的部分会自动跳过，不会重复起进程。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
PORT = 8600
HOST_IP = "172.30.208.1"          # WSL2 访问 Windows 宿主的网关
PORTAL = "https://golden-peony-56b920.netlify.app/"
LOG = ROOT / "logs" / "ui-8600.log"

DETACHED = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def health(timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def start_server() -> bool:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    f = open(LOG, "ab")
    subprocess.Popen(
        [str(PY), "-X", "utf8", "-u", "run_ui.py", "--host", "0.0.0.0", "--port", str(PORT)],
        cwd=str(ROOT), stdout=f, stderr=f, creationflags=DETACHED, close_fds=True,
    )
    for _ in range(40):                      # 最多等 20 秒
        time.sleep(0.5)
        if health():
            return True
    return False


def tunnel_alive() -> bool:
    # 用 -x 精确匹配进程名，避免 pgrep -f 把自身命令行也匹配进来
    r = subprocess.run(["wsl", "-e", "sh", "-c", "pgrep -x ngrok >/dev/null"],
                       capture_output=True)
    return r.returncode == 0


def start_tunnel() -> bool:
    cmd = (f"exec $HOME/.local/bin/ngrok http {HOST_IP}:{PORT} --log stdout "
           f">> /tmp/ngrok.log 2>&1")
    subprocess.Popen(["wsl", "-e", "sh", "-c", cmd],
                     creationflags=DETACHED, close_fds=True)
    for _ in range(30):                      # 最多等 15 秒
        time.sleep(0.5)
        if tunnel_alive():
            return True
    return False


def stop_all() -> None:
    # Windows 服务：按监听端口找 PID（netstat 输出在中文系统是 GBK）
    try:
        raw = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True).stdout
        out = raw.decode("gbk", errors="ignore")
        pids = {ln.split()[-1] for ln in out.splitlines()
                if f":{PORT}" in ln and "LISTENING" in ln}
        if not pids:
            print("  服务本来就没在跑")
        for pid in pids:
            subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
            print(f"  已停止服务进程 PID {pid}")
    except Exception as exc:
        print(f"  停止服务失败：{exc}")
    # WSL 隧道
    subprocess.run(["wsl", "-e", "sh", "-c", "pkill -x ngrok"], capture_output=True)
    print("  已停止 ngrok 隧道")


def main() -> int:
    ap = argparse.ArgumentParser(description="一键启动知识库服务与隧道")
    ap.add_argument("--stop", action="store_true", help="停止服务与隧道")
    ap.add_argument("--no-browser", action="store_true", help="不打开浏览器")
    args = ap.parse_args()

    if args.stop:
        print("正在停止…")
        stop_all()
        return 0

    # 1) Windows 服务
    if health():
        print("[1/3] 服务已在运行")
    else:
        print("[1/3] 启动服务…")
        if not start_server():
            print(f"  失败：服务没起来，看日志 {LOG}")
            return 1
        print("  已就绪")

    # 2) ngrok 隧道
    if tunnel_alive():
        print("[2/3] 隧道已在运行")
    else:
        print("[2/3] 启动隧道…")
        if not start_tunnel():
            print("  失败：隧道没起来，WSL 里看 /tmp/ngrok.log")
            return 1
        print("  已就绪")

    # 3) 入口页
    print(f"[3/3] 入口页：{PORTAL}")
    if not args.no_browser:
        webbrowser.open(PORTAL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
