"""示例预定义任务 + 默认注册表构造。

把你现有的 Appium/Pytest 用例在这里登记成 TaskSpec 即可。
"""
from __future__ import annotations

from .registry import TaskRegistry, TaskSpec


def build_default_registry() -> TaskRegistry:
    reg = TaskRegistry()

    # 示例:演示用的占位冒烟(无需真机即可被 demo 选中)
    reg.register(
        TaskSpec(
            task_id="demo_smoke",
            title="Demo 冒烟(示例用例)",
            pytest_target="tests/test_example.py",
            keywords=["demo", "示例"],
            platforms=["android"],
            description="不依赖真机的示例测试,用于验证整条闭环链路。",
        )
    )

    # 充值页面(真机 Appium 用例 —— 已有真实脚本)
    reg.register(
        TaskSpec(
            task_id="recharge_page",
            title="充值页面/钱包检查",
            pytest_target="tests/test_recharge_page.py",
            keywords=["充值按钮", "钱包", "recharge"],
            platforms=["android"],
            description="账号页校验:充值按钮、我的钱包、金币/奖励币是否展示。",
        )
    )

    return reg
