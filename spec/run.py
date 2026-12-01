#!/usr/bin/env python
"""StudySystem 资产审计 + 需求对照运行器。

用法（在 StudySystem 目录下）：
    .venv/Scripts/python spec/run.py                # 审计 + 全部需求
    .venv/Scripts/python spec/run.py --only A1,B1   # 只跑指定需求
    .venv/Scripts/python spec/run.py --strict       # 任一 P0 未通过则退出码 1
    .venv/Scripts/python spec/run.py --json out.json

输出：
- 控制台：资产清单、完整性检查、缺陷发现、需求逐条结果；
- spec/report.json：机器可读报告（含规格封存哈希）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spec import assets, contract  # noqa: E402
import spec.requirements  # noqa: F401,E402  触发需求注册


def spec_seal() -> str:
    digest = hashlib.sha256()
    for path in sorted((ROOT / "spec").glob("*.py")):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def print_assets(report: assets.AuditReport) -> None:
    inv = report.inventory
    print("=== 资产审计 ===")
    print(
        f"资料目录: {inv['material_files']} 份 / {inv['material_mb']} MB "
        f"{inv['material_by_ext']} | documents: {inv['documents']} | "
        f"课程目录: {len(inv['course_dirs'])} | DB: {inv['db_mb']} MB"
    )
    print("-- 完整性检查 --")
    for check in report.checks:
        mark = "OK  " if check["ok"] else "FAIL"
        print(f"[{mark}] {check['name']}：{check['detail']}")
    print(f"-- 发现 {len(report.findings)} 项 --")
    for f in report.findings:
        print(f"[{f.severity}] {f.id} {f.title}")
        print(f"       证据: {f.evidence}")
        print(f"       影响: {f.impact}")


def print_requirements(results: list[contract.Result]) -> None:
    print(f"\n=== 需求对照（{len(results)} 条）===")
    for r in results:
        mark = {"PASS": "PASS", "FAIL": "FAIL", "ERROR": "ERR "}[r.status]
        print(f"[{mark}] {r.req.id} {r.req.title} ({r.req.priority}, {r.elapsed_ms}ms)")
        if r.status != "PASS":
            print(f"       {r.detail}")


def main() -> int:
    parser = argparse.ArgumentParser(description="StudySystem 资产审计与需求对照")
    parser.add_argument("--only", default="", help="只跑指定需求，逗号分隔，例如 A1,B1")
    parser.add_argument("--json", default=str(ROOT / "spec" / "report.json"), help="报告输出路径")
    parser.add_argument("--strict", action="store_true", help="任一 P0 未通过则返回退出码 1")
    parser.add_argument("--skip-assets", action="store_true", help="跳过资产审计")
    parser.add_argument("--list", action="store_true", help="只打印需求清单，不执行")
    args = parser.parse_args()

    if args.list:
        for req in contract.REGISTRY:
            print(f"{req.id} [{req.priority}] {req.title}")
            print(f"    需求: {req.statement}")
            print(f"    验收: {req.acceptance}")
        print(f"\n规格封存 SHA-256: {spec_seal()}")
        return 0

    only = {x.strip() for x in args.only.split(",") if x.strip()} or None
    report = None if args.skip_assets else assets.audit()
    if report is not None:
        print_assets(report)
        print()

    results = contract.run(only=only)
    print_requirements(results)

    passed = sum(1 for r in results if r.status == "PASS")
    failed = sum(1 for r in results if r.status == "FAIL")
    errored = sum(1 for r in results if r.status == "ERROR")
    p0_bad = [r.req.id for r in results if r.req.priority == "P0" and r.status != "PASS"]

    print("\n=== 汇总 ===")
    print(f"需求: {len(results)} | PASS {passed} | FAIL {failed} | ERROR {errored}")
    print(f"未通过的 P0: {', '.join(p0_bad) if p0_bad else '无'}")
    if report is not None:
        by_sev: dict[str, int] = {}
        for f in report.findings:
            by_sev[f.severity] = by_sev.get(f.severity, 0) + 1
        print(f"缺陷: {by_sev}")

    seal = spec_seal()
    payload = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "spec_sha256": seal,
        "audit": report.to_dict() if report is not None else None,
        "requirements": [r.to_dict() for r in results],
        "summary": {
            "total": len(results),
            "pass": passed,
            "fail": failed,
            "error": errored,
            "p0_failed": p0_bad,
        },
    }
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n规格封存 SHA-256: {seal}")
    print(f"报告: {out}")
    print("提示: 先记录此哈希，再展开你自己的需求清单，对照时逐条比对，避免相互影响。")

    if args.strict and p0_bad:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
