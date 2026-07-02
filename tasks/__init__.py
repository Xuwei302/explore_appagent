"""tasks 包:预定义测试任务注册表。"""
from .examples import build_default_registry
from .registry import TaskRegistry, TaskSpec

__all__ = ["TaskRegistry", "TaskSpec", "build_default_registry"]
