"""Agent 抽象层 —— 防锁死的核心。

设计目标:飞书层 / 调度层 永远只依赖 `TestAgent` 这个抽象接口,
而不直接调用 kiro-cli 或任何具体工具。将来想从 Kiro 换成 Droidrun、
自建 agent loop 或任意支持 MCP 的客户端时,只需新增一个 TestAgent 的
子类、改一行配置,其余所有代码(网关、Appium、测试脚本)原封不动。
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class TaskStatus(str, Enum):
    """任务最终状态。"""

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"        # 框架/环境异常,非用例失败
    SKIPPED = "skipped"


@dataclass
class TestResult:
    """所有 Agent 执行后统一返回的结构。

    无论底层是 Kiro、Droidrun 还是直接跑 Pytest,都收敛成这一个结构,
    这样汇报层(report)只需面对一种数据形态。
    """

    status: TaskStatus
    summary: str = ""
    # 原始日志 / stdout,供排查
    logs: str = ""
    # 失败截图、录屏等产物的本地路径
    artifacts: List[str] = field(default_factory=list)
    # 子进程退出码(headless agent 用得上)
    exit_code: Optional[int] = None
    # 执行耗时(秒)
    duration_s: float = 0.0
    # 任意附加元数据
    meta: Dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == TaskStatus.PASSED


@dataclass
class TaskRequest:
    """一次测试请求的标准载体。

    由 NLU 解析自然语言后产出,交给 Agent 执行。
    """

    # 给 agent 看的自然语言指令(无现成脚本时直接转交)
    instruction: str
    # 已命中的预定义任务 id(有现成脚本时填,否则为空)
    task_id: Optional[str] = None
    # 目标平台:android / ios
    platforms: List[str] = field(default_factory=lambda: ["android"])
    # 解析出的结构化参数,如 {"module": "payment"}
    params: Dict[str, str] = field(default_factory=dict)
    # 触发来源(飞书用户/群),用于鉴权与回执
    origin: Optional[str] = None
    # 来源会话 id(飞书 chat_id),用于把运行中的子进程登记到对应会话以便取消
    chat_id: Optional[str] = None


@dataclass
class Feedback:
    """上一轮失败的"现场",喂回给 Agent 让它看着改(闭环自修正用)。"""

    prev_test_file: str               # 上一版用例文件路径
    failure_summary: str = ""         # 失败摘要(通过/失败统计)
    failure_logs: str = ""            # 关键失败日志(已去噪)
    screenshots: List[str] = field(default_factory=list)   # 失败时截图路径(供 Kiro 看图)
    element_dumps: List[str] = field(default_factory=list)  # 失败时界面元素快照(json)
    iteration: int = 1                # 当前是第几次修正


class TestAgent(ABC):
    """可替换的测试执行 Agent 抽象接口。

    任何"能听懂一句话并完成 app 内测试"的后端都实现这个接口即可接入。
    """

    #: 子类覆盖,便于日志/配置识别
    name: str = "base"

    @abstractmethod
    def run_task(self, request: TaskRequest, feedback: "Optional[Feedback]" = None) -> TestResult:
        """执行一次测试任务并返回统一结果。

        :param feedback: 非空时表示这是"修正轮"——上一版失败的现场,Agent 应据此改进。
        """
        raise NotImplementedError

    def health_check(self) -> bool:
        """检查该 agent 当前是否可用(可选覆盖)。"""
        return True

    # --- 工具方法,供子类复用计时 ---
    @staticmethod
    def _timed(start: float) -> float:
        return round(time.time() - start, 3)
