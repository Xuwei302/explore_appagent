"""agents 包:可替换的测试执行 Agent。"""
from .base import Feedback, TaskRequest, TaskStatus, TestAgent, TestResult
from .droidrun_agent import DroidrunAgent
from .factory import create_agent, register_agent
from .kiro_agent import KiroAgent
from .mock_agent import MockAgent

__all__ = [
    "TestAgent",
    "TestResult",
    "TaskRequest",
    "TaskStatus",
    "Feedback",
    "KiroAgent",
    "DroidrunAgent",
    "MockAgent",
    "create_agent",
    "register_agent",
]
