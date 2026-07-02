"""Pytest 运行器 —— 执行"有现成脚本"的预定义任务。

通过子进程跑 pytest,生成 JUnit XML 报告并解析成统一的 TestResult。
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from typing import List, Optional

from agents.base import TaskStatus, TestResult
from tasks.registry import TaskSpec


class PytestRunner:
    def __init__(
        self,
        working_dir: Optional[str] = None,
        python_bin: str = "python3",
        timeout_s: int = 1800,
        artifacts_dir: Optional[str] = None,
    ) -> None:
        self.working_dir = working_dir
        self.python_bin = python_bin
        self.timeout_s = timeout_s
        # 截图等产物目录;默认 working_dir/artifacts
        self.artifacts_dir = artifacts_dir or (
            os.path.join(working_dir, "artifacts") if working_dir else "artifacts"
        )
        # HTML 报告目录
        self.reports_dir = (
            os.path.join(working_dir, "reports") if working_dir else "reports"
        )

    def _collect_artifacts(self, since: float) -> List[str]:
        """收集本次运行期间(mtime >= since)新生成的截图/产物。"""
        out: List[str] = []
        if not os.path.isdir(self.artifacts_dir):
            return out
        for name in os.listdir(self.artifacts_dir):
            if not name.lower().endswith((".png", ".jpg", ".jpeg", ".mp4")):
                continue
            p = os.path.join(self.artifacts_dir, name)
            try:
                if os.path.getmtime(p) >= since - 1:  # 容差1秒
                    out.append(p)
            except OSError:
                continue
        return sorted(out, key=lambda x: os.path.getmtime(x))

    def run(self, spec: TaskSpec, keyword: Optional[str] = None,
            chat_id: Optional[str] = None) -> TestResult:
        start = time.time()
        xml_path = tempfile.mktemp(suffix=".xml", prefix=f"junit_{spec.task_id}_")
        os.makedirs(self.reports_dir, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        html_path = os.path.join(self.reports_dir, f"{spec.task_id}_{ts}.html")
        cmd: List[str] = [
            self.python_bin, "-m", "pytest",
            spec.pytest_target,
            f"--junitxml={xml_path}",
            f"--html={html_path}",
            "--self-contained-html",
            "-q",
        ]
        kw = keyword or spec.pytest_keyword
        if kw:
            cmd += ["-k", kw]

        try:
            from scheduler.cancel import registry
            proc = subprocess.Popen(
                cmd,
                cwd=self.working_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except FileNotFoundError:
            return TestResult(
                status=TaskStatus.ERROR,
                summary="未找到 pytest,请先安装(pip install pytest pytest-html)。",
                duration_s=round(time.time() - start, 3),
            )

        if chat_id:
            registry.add(chat_id, proc)
        try:
            try:
                stdout_text, stderr_text = proc.communicate(timeout=self.timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return TestResult(
                    status=TaskStatus.ERROR,
                    summary=f"Pytest 超时(>{self.timeout_s}s)",
                    duration_s=round(time.time() - start, 3),
                )
        finally:
            if chat_id:
                registry.remove(chat_id, proc)

        return_code = proc.returncode
        result = self._parse_junit(xml_path, return_code)
        result.logs = (stdout_text or "") + (
            "\n[stderr]\n" + stderr_text if stderr_text else ""
        )
        result.duration_s = round(time.time() - start, 3)
        result.exit_code = return_code
        result.meta["task_id"] = spec.task_id
        # 主产物:自包含 HTML 报告(截图已内嵌);作为附件回传飞书
        if os.path.exists(html_path):
            result.meta["report_html"] = html_path
            result.artifacts = [html_path]
        else:
            result.artifacts = self._collect_artifacts(start)
        if os.path.exists(xml_path):
            try:
                os.remove(xml_path)
            except OSError:
                pass
        return result

    @staticmethod
    def _parse_junit(xml_path: str, return_code: int) -> TestResult:
        if not os.path.exists(xml_path):
            # 没生成报告:大概率收集阶段就出错
            status = TaskStatus.PASSED if return_code == 0 else TaskStatus.ERROR
            return TestResult(status=status, summary="未生成 JUnit 报告")

        try:
            root = ET.parse(xml_path).getroot()
        except ET.ParseError:
            return TestResult(status=TaskStatus.ERROR, summary="JUnit 报告解析失败")

        # 兼容 <testsuites> 包裹或单个 <testsuite>
        suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
        total = failures = errors = skipped = 0
        for s in suites:
            total += int(s.get("tests", 0))
            failures += int(s.get("failures", 0))
            errors += int(s.get("errors", 0))
            skipped += int(s.get("skipped", 0))

        passed = total - failures - errors - skipped
        if errors:
            status = TaskStatus.ERROR
        elif failures:
            status = TaskStatus.FAILED
        elif total == 0:
            status = TaskStatus.ERROR
        else:
            status = TaskStatus.PASSED

        summary = (
            f"共 {total} 项 | 通过 {passed} | 失败 {failures} | "
            f"错误 {errors} | 跳过 {skipped}"
        )
        return TestResult(
            status=status,
            summary=summary,
            meta={
                "total": str(total),
                "passed": str(passed),
                "failures": str(failures),
                "errors": str(errors),
                "skipped": str(skipped),
            },
        )
