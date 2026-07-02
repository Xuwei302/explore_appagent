"""MockAgent —— 离线 demo 用的假 agent。

不真正调用 kiro-cli / 设备,只回显它"会做什么",用于在没有真机/凭证时
快速验证整条链路(网关 -> 解析 -> 分流 -> Agent 分支 -> 汇报)。
"""
from __future__ import annotations

import time

from .base import TaskRequest, TaskStatus, TestAgent, TestResult


class MockAgent(TestAgent):
    name = "mock"

    def __init__(self, **kwargs) -> None:
        self._kwargs = kwargs

    def run_task(self, request: TaskRequest, feedback=None) -> TestResult:
        start = time.time()
        platforms = "、".join(request.platforms)
        return TestResult(
            status=TaskStatus.PASSED,
            summary=(
                f"[MOCK] 无现成脚本,本应转交真实 Agent 临场处理。\n"
                f"  指令: {request.instruction}\n"
                f"  平台: {platforms}\n"
                f"  真实模式下将调用: kiro-cli chat --no-interactive "
                f"--agent app-test-agent \"...\""
            ),
            logs="[MOCK] 这里会是 Kiro 写用例 + 跑 Appium 的真实日志。",
            duration_s=self._timed(start),
            meta={"agent": self.name},
        )
