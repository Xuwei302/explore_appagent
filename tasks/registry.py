"""tasks 任务注册表 —— "有现成脚本"的快路径。

这里登记所有你已经写好、审核过的稳定测试任务(如支付冒烟、登录回归)。
调度器命中其中之一时,直接交给 runner 跑对应的 Pytest 用例,
快速、确定、可复现 —— 不经过 LLM 临场生成。

Kiro 临场写出并验证通过的新用例,沉淀后也在这里登记一条,
下次同类请求就自动走快路径。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class TaskSpec:
    """一个预定义测试任务的描述。"""

    task_id: str
    # 人类可读名称,用于报告
    title: str
    # pytest 选择器:文件路径,或 -k / -m 表达式
    pytest_target: str
    # 可选的 -k 关键字表达式(策略/子集)
    pytest_keyword: Optional[str] = None
    # 支持的平台
    platforms: List[str] = field(default_factory=lambda: ["android", "ios"])
    # 触发该任务的自然语言关键词(给 NLU 做粗匹配的兜底)
    keywords: List[str] = field(default_factory=list)
    description: str = ""


class TaskRegistry:
    """预定义任务的注册容器。"""

    def __init__(self) -> None:
        self._tasks: Dict[str, TaskSpec] = {}

    def register(self, spec: TaskSpec) -> None:
        if spec.task_id in self._tasks:
            raise ValueError(f"任务 id 重复: {spec.task_id}")
        self._tasks[spec.task_id] = spec

    def get(self, task_id: str) -> Optional[TaskSpec]:
        return self._tasks.get(task_id)

    def all(self) -> List[TaskSpec]:
        return list(self._tasks.values())

    def match_by_keyword(self, text: str) -> Optional[TaskSpec]:
        """关键词粗匹配:NLU 不可用时的兜底分流手段。"""
        lowered = text.lower()
        for spec in self._tasks.values():
            for kw in spec.keywords:
                if kw.lower() in lowered:
                    return spec
        return None

    def describe(self) -> str:
        """生成任务清单文本,可喂给 NLU 做意图匹配。"""
        lines = []
        for s in self._tasks.values():
            lines.append(f"- {s.task_id}: {s.title} (平台: {', '.join(s.platforms)})")
        return "\n".join(lines) if lines else "(暂无预定义任务)"
