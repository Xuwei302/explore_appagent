"""DroidrunAgent —— 替换示例(占位)。

存在的意义:证明"防锁死"不是空话。将来若不再用 Kiro,只需把这个
占位实现补全(对接 https://github.com/droidrun/droidrun —— 开源、
MIT、LLM 无关的自然语言移动端自动化框架),然后在 config 里把
agent.backend 从 "kiro" 改成 "droidrun" 即可。

网关层、调度层、Appium 层、所有沉淀的测试脚本都无需改动。
"""
from __future__ import annotations

import time

from .base import TaskRequest, TaskStatus, TestAgent, TestResult


class DroidrunAgent(TestAgent):
    name = "droidrun"

    def __init__(self, llm: str = "claude", **kwargs) -> None:
        # TODO: 初始化 droidrun(选择 LLM、连接 adb 设备等)
        self.llm = llm
        self._kwargs = kwargs

    def health_check(self) -> bool:
        # TODO: 检查 droidrun 是否安装、adb 是否连上设备
        return False

    def run_task(self, request: TaskRequest, feedback=None) -> TestResult:
        start = time.time()
        # TODO: 调用 droidrun 用自然语言驱动设备执行 request.instruction
        return TestResult(
            status=TaskStatus.ERROR,
            summary="DroidrunAgent 尚未实现 —— 这是用于演示可替换性的占位实现。",
            duration_s=self._timed(start),
            meta={"agent": self.name},
        )
