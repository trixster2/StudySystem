"""桌面快捷方式用的启动器：确保服务在跑，然后打开指定科目的页面。

用法（供快捷方式调用，也可以直接在命令行用）：
    pythonw.exe launch.py crs_9910d61fe6314bd5     # 打开「电路」
    pythonw.exe launch.py crs_dcba980cc0c82a4c     # 打开「大学物理」
    pythonw.exe launch.py                          # 打开默认科目

设计要点：
- 服务没起就后台拉起一个（DETACHED_PROCESS，不弹控制台），日志写 logs/ui-8600.log；
- 起好之后用系统默认浏览器打开 /c/<course_id>；
- 已经在跑就直接开页面，不会起第二个实例抢端口。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8600
BASE = f"http://127.0.0.1:{PORT}"
LOG = ROOT / "logs" / f"ui-{PORT}.log"

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def alive(timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"{BASE}/api/health", timeout=timeout) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def start_server() -> None:
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    log = open(LOG, "ab")
    flags = 0
    if sys.platform == "win32":
        flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [str(py), "-u", str(ROOT / "run_ui.py"), "--port", str(PORT)],
        cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        creationflags=flags, close_fds=True,
    )


def stop_server() -> bool:
    """按端口找到监听进程并结束它（后台服务没有控制台，只能这样关）。"""
    if sys.platform != "win32":
        return False
    ps = (
        "$c = Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue;"
        "if ($c) { $c.OwningProcess | Select-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force } }"
        % PORT
    )
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True)
    return r.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="启动知识库并打开指定科目")
    ap.add_argument("course", nargs="?", default="", help="course_id，留空用默认科目")
    ap.add_argument("--no-browser", action="store_true", help="只确保服务在跑，不打开浏览器（自测用）")
    ap.add_argument("--stop", action="store_true", help="停止后台服务")
    args = ap.parse_args()

    if args.stop:
        ok = stop_server()
        print("已停止" if ok else "停止失败")
        return 0 if ok else 1

    if not alive():
        start_server()
        for _ in range(60):          # 最多等 30 秒
            time.sleep(0.5)
            if alive():
                break
        else:
            print(f"服务启动超时，请查看 {LOG}")
            return 1

    url = f"{BASE}/c/{args.course}" if args.course else BASE
    if args.no_browser:
        print(url)
        return 0
    webbrowser.open(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
