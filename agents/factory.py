"""Agent 工厂 —— 唯一的"换 agent"开关。

整个系统只有这里知道具体用的是哪个 agent 后端。换后端 = 改配置里的
agent.backend 字段(kiro / droidrun / ...),其余代码零改动。
"""
from __future__ import annotations

from typing import Any, Dict

from .base import TestAgent
from .droidrun_agent import DroidrunAgent
from .kiro_agent import KiroAgent
from .mock_agent import MockAgent

# 已注册的 agent 后端:名字 -> 类
_REGISTRY: Dict[str, type] = {
    "kiro": KiroAgent,
    "droidrun": DroidrunAgent,
    "mock": MockAgent,
}


def create_agent(backend: str, **options: Any) -> TestAgent:
    """根据后端名构造对应的 TestAgent 实例。

    :param backend: "kiro" / "droidrun" / 你将来注册的任意后端
    :param options: 透传给对应 agent 构造函数的参数
    """
    backend = (backend or "kiro").lower()
    if backend not in _REGISTRY:
        raise ValueError(
            f"未知的 agent 后端: {backend!r}。已注册: {list(_REGISTRY)}"
        )
    return _REGISTRY[backend](**options)


def register_agent(name: str, cls: type) -> None:
    """注册自定义 agent 后端(供外部扩展)。"""
    if not issubclass(cls, TestAgent):
        raise TypeError(f"{cls} 必须是 TestAgent 的子类")
    _REGISTRY[name.lower()] = cls
