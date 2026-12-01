"""需求契约：登记、执行与结果结构。

一条需求 = 编号 + 陈述 + 验收标准 + 可执行检查。
检查通过返回 None；不满足时抛 AssertionError（带证据）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .fixtures import Ctx, Sandbox

REGISTRY: list["Requirement"] = []


@dataclass(frozen=True)
class Requirement:
    id: str
    title: str
    category: str
    priority: str
    statement: str
    acceptance: str
    source: str
    check: Callable[[Ctx], None] = field(repr=False, compare=False)


def requirement(
    rid: str,
    title: str,
    *,
    category: str,
    priority: str,
    statement: str,
    acceptance: str,
    source: str = "README / 代码契约",
):
    def deco(fn: Callable[[Ctx], None]):
        REGISTRY.append(
            Requirement(
                id=rid,
                title=title,
                category=category,
                priority=priority,
                statement=statement,
                acceptance=acceptance,
                source=source,
                check=fn,
            )
        )
        return fn

    return deco


@dataclass
class Result:
    req: Requirement
    status: str  # PASS / FAIL / ERROR
    detail: str
    elapsed_ms: int

    def to_dict(self) -> dict:
        return {
            "id": self.req.id,
            "title": self.req.title,
            "category": self.req.category,
            "priority": self.req.priority,
            "statement": self.req.statement,
            "acceptance": self.req.acceptance,
            "source": self.req.source,
            "status": self.status,
            "detail": self.detail,
            "elapsed_ms": self.elapsed_ms,
        }


def run(only: set[str] | None = None) -> list[Result]:
    results: list[Result] = []
    for req in REGISTRY:
        if only and req.id not in only:
            continue
        started = time.perf_counter()
        status, detail = "PASS", ""
        try:
            with Sandbox() as ctx:
                req.check(ctx)
        except AssertionError as exc:
            status, detail = "FAIL", str(exc) or "断言失败"
        except Exception as exc:  # noqa: BLE001 - 审计需要保留原始异常
            status, detail = "ERROR", f"{type(exc).__name__}: {exc}"
        results.append(
            Result(
                req=req,
                status=status,
                detail=detail,
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
        )
    return results
