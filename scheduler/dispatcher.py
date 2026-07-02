"""二级路由分发器 —— 整个系统的决策核心。

收到一个 TaskRequest,决定走哪条路:
  ┌─ 命中预定义任务(有现成脚本)─→ PytestRunner 跑稳定脚本(快/确定)
  └─ 无现成脚本 ─→ Kiro 临场**写一个 pytest 用例文件** ─→ 再由 PytestRunner
                   统一运行该文件,产出与现成脚本路一致的 HTML 报告(内嵌截图)。

无论走哪条,最终都收敛成统一的 TestResult(带 HTML 报告),交给上层汇报。
"""
from __future__ import annotations

import os
from typing import Optional

from agents.base import TaskRequest, TaskStatus, TestAgent, TestResult
from runner.pytest_runner import PytestRunner
from tasks.registry import TaskRegistry, TaskSpec


class Dispatcher:
    def __init__(
        self,
        registry: TaskRegistry,
        agent: TestAgent,
        runner: Optional[PytestRunner] = None,
        max_self_heal_iters: int = 3,
    ) -> None:
        self.registry = registry
        self.agent = agent
        self.runner = runner or PytestRunner()
        from scheduler.iterative import IterativeRunner
        self._iterative = IterativeRunner(
            agent=agent,
            runner=self.runner,
            working_dir=self.runner.working_dir or ".",
            max_iters=max_self_heal_iters,
        )

    def dispatch(self, request: TaskRequest) -> TestResult:
        # 路 1:有现成脚本 —— 走 Pytest 快路径
        if request.task_id:
            spec = self.registry.get(request.task_id)
            # 任务存在且脚本文件确实在,才走快路径;否则当作"无现成脚本"交给 Kiro
            if spec is not None and self._resolve(spec.pytest_target):
                result = self.runner.run(
                    spec,
                    keyword=request.params.get("keyword"),
                    chat_id=request.chat_id,
                )
                result.meta["route"] = "predefined_script"
                result.meta["title"] = spec.title
                return result

        # 路 2:无现成脚本 —— 交给"闭环自修正"运行器(Kiro 写→跑→看图改→再跑)
        return self._iterative.run(request)

    def _resolve(self, rel_or_abs: str) -> Optional[str]:
        """把路径解析成存在的绝对路径,否则 None。"""
        if not rel_or_abs:
            return None
        base = self.runner.working_dir or os.getcwd()
        cand = rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(base, rel_or_abs)
        return cand if os.path.isfile(cand) else None
