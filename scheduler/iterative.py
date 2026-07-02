"""闭环自修正运行器 —— 给 Kiro 装上"眼睛 + 重试"。

流程:Kiro 写用例 → PytestRunner 真机跑 → 失败则收集"失败现场"(截图+元素快照+日志)
→ 回灌给 Kiro 让它**看图改错** → 再跑。带退出护栏(最多 N 次 / 同错即停 / 无文件即止)。

为什么有效:Kiro 底层是多模态模型,修正轮里它会用 read(Image) 打开失败截图,
亲眼看清界面再改——直接根治"盲写点错按钮 / 误判成功"。
"""
from __future__ import annotations

import glob
import os
import time
from typing import List, Optional

from agents.base import Feedback, TaskRequest, TaskStatus, TestAgent, TestResult
from report.formatter import strip_ansi
from runner.pytest_runner import PytestRunner
from tasks.registry import TaskSpec


class IterativeRunner:
    def __init__(
        self,
        agent: TestAgent,
        runner: PytestRunner,
        working_dir: str,
        max_iters: int = 3,
    ) -> None:
        self.agent = agent
        self.runner = runner
        self.working_dir = working_dir
        self.max_iters = max(1, max_iters)
        self._loop_dir = os.path.join(working_dir, "artifacts", "_loop")

    def run(self, request: TaskRequest) -> TestResult:
        feedback: Optional[Feedback] = None
        last_result: Optional[TestResult] = None
        prev_signature: Optional[str] = None

        for i in range(1, self.max_iters + 1):
            self._clear_loop_dir()

            # 1) Kiro 写(首轮)或改(修正轮,带失败现场)
            agent_result = self.agent.run_task(request, feedback=feedback)
            authored = (agent_result.meta.get("authored_test") or "").strip()
            abs_path = self._resolve(authored)
            if not abs_path:
                # Kiro 没产出可用文件 —— 无法进入"跑"的环节,直接返回它的结果
                agent_result.meta["route"] = "agent_adhoc"
                agent_result.meta["iterations"] = str(i)
                agent_result.meta.setdefault("title", request.instruction[:40])
                return agent_result

            # 2) 真机跑
            spec = TaskSpec(
                task_id="adhoc",
                title=request.instruction[:40],
                pytest_target=authored,
                platforms=request.platforms,
            )
            result = self.runner.run(spec, chat_id=request.chat_id)
            result.meta["route"] = "agent_adhoc"
            result.meta["title"] = request.instruction[:40]
            result.meta["authored_by"] = "kiro"
            result.meta["authored_test"] = authored
            result.meta["iterations"] = str(i)
            last_result = result

            # 3) 通过 → 收工
            if result.status == TaskStatus.PASSED:
                result.meta["self_heal"] = f"第 {i} 次通过"
                return result

            # 4) 退出护栏:同样的失败连续两次 → 没进展,停
            sig = self._signature(result)
            if sig == prev_signature:
                result.meta["self_heal"] = f"第 {i} 次仍失败且与上次相同,停止自修正"
                return result
            prev_signature = sig

            # 5) 还有机会 → 收集失败现场,构造 feedback 给下一轮
            if i < self.max_iters:
                feedback = self._collect_feedback(authored, result, i + 1)

        # 用尽次数仍未通过
        if last_result is not None:
            last_result.meta["self_heal"] = f"自修正 {self.max_iters} 次仍未通过"
        return last_result  # type: ignore[return-value]

    # ---- 内部工具 ----
    def _clear_loop_dir(self) -> None:
        if os.path.isdir(self._loop_dir):
            for f in glob.glob(os.path.join(self._loop_dir, "*")):
                try:
                    os.remove(f)
                except OSError:
                    pass

    def _resolve(self, rel_or_abs: str) -> Optional[str]:
        if not rel_or_abs:
            return None
        base = self.working_dir
        cand = rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(base, rel_or_abs)
        return cand if os.path.isfile(cand) else None

    def _signature(self, result: TestResult) -> str:
        """用失败摘要 + 失败用例行做"是否同一个错"的判断。"""
        lines = []
        for ln in strip_ansi(result.logs or "").splitlines():
            if ln.startswith("FAILED ") or "Error" in ln or "assert" in ln.lower():
                lines.append(ln.strip())
        return (result.summary or "") + "\n" + "\n".join(sorted(set(lines))[:8])

    def _collect_feedback(self, prev_file: str, result: TestResult, next_iter: int) -> Feedback:
        shots: List[str] = sorted(glob.glob(os.path.join(self._loop_dir, "*.png")))
        dumps: List[str] = sorted(glob.glob(os.path.join(self._loop_dir, "*.json")))
        # 失败日志去噪 + 取尾部
        clean = "\n".join(
            ln for ln in strip_ansi(result.logs or "").splitlines()
            if ln.strip() and not ln.lstrip().startswith(("--", "=", "- generated", "- Generated"))
        )
        return Feedback(
            prev_test_file=prev_file,
            failure_summary=result.summary or result.status.value,
            failure_logs=clean,
            screenshots=shots[:2],
            element_dumps=dumps[:1],
            iteration=next_iter,
        )
