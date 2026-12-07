"""启动独立 Web 界面（人类检索 + HTTP API）。

用法：
    .venv/Scripts/python run_ui.py                 # 本机访问 http://127.0.0.1:8600
    .venv/Scripts/python run_ui.py --port 8700     # 换端口
    .venv/Scripts/python run_ui.py --host 0.0.0.0  # 局域网内其他人也能访问

注意：--host 0.0.0.0 会把只读知识库暴露给同网段设备，公网部署请自行加反向代理与鉴权。
"""
from __future__ import annotations

import argparse

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser(description="StudySystem Web 界面")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（局域网共享用 0.0.0.0）")
    ap.add_argument("--port", type=int, default=8600, help="监听端口")
    ap.add_argument("--reload", action="store_true", help="改代码自动重载（开发用）")
    args = ap.parse_args()

    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    print(f"  网页   http://{shown}:{args.port}/")
    print(f"  API    http://{shown}:{args.port}/docs")
    if args.host in ("0.0.0.0", "::"):
        print("  已监听全部网卡：同网段设备用本机 IP 访问同一端口。")
    uvicorn.run("server.app:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
