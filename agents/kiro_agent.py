"""KiroAgent —— 默认实现:调用 kiro-cli 无头模式临场写代码/驱动设备。

对应"没有现成脚本"的场景:把整段自然语言指令转交给 Kiro,
由 Kiro(底层多模态大模型)读项目、写 Appium 用例、运行、返回结果。

调用方式基于已验证的 Kiro CLI 文档:
    kiro-cli chat --no-interactive --trust-all-tools --agent <name> "指令"
- --no-interactive : 无头模式,执行完即退出
- --trust-all-tools / --trust-tools : 避免在工具审批处挂起
- 返回标准退出码:0 成功 / 1 失败 / 2 参数错误

安全提示:--trust-all-tools 会让 Kiro 能在本机写文件、跑命令。
生产中务必配合受限的 --agent 配置(见 kiro_agents/app-test-agent.json),
用 allowedPaths / allowedCommands 把它锁在测试目录与测试命令内。
"""
from __future__ import annotations

import re
import subprocess
import time
from typing import List, Optional

from .base import TaskRequest, TaskStatus, TestAgent, TestResult


class KiroAgent(TestAgent):
    name = "kiro"

    def __init__(
        self,
        kiro_bin: str = "kiro-cli",
        agent_config: Optional[str] = "app-test-agent",
        working_dir: Optional[str] = None,
        trust_all_tools: bool = False,
        trust_tools: Optional[List[str]] = None,
        timeout_s: int = 1800,
    ) -> None:
        """
        :param kiro_bin: kiro-cli 可执行文件路径
        :param agent_config: 受限的 Kiro agent 名称(强烈建议使用,见安全提示)
        :param working_dir: 在哪个项目目录下执行(Kiro 会读该目录的代码)
        :param trust_all_tools: 是否放开所有工具(便利但有风险)
        :param trust_tools: 仅放开指定工具(更安全的折中)
        :param timeout_s: 单次任务超时(秒),防止挂死
        """
        self.kiro_bin = kiro_bin
        self.agent_config = agent_config
        self.working_dir = working_dir
        self.trust_all_tools = trust_all_tools
        self.trust_tools = trust_tools or []
        self.timeout_s = timeout_s

    def _build_command(self, instruction: str) -> List[str]:
        cmd: List[str] = [self.kiro_bin, "chat", "--no-interactive"]
        if self.agent_config:
            cmd += ["--agent", self.agent_config]
        if self.trust_all_tools:
            cmd.append("--trust-all-tools")
        elif self.trust_tools:
            cmd.append("--trust-tools=" + ",".join(self.trust_tools))
        cmd.append(instruction)
        return cmd

    def health_check(self) -> bool:
        try:
            r = subprocess.run(
                [self.kiro_bin, "--version"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            return r.returncode == 0
        except (FileNotFoundError, subprocess.SubprocessError):
            return False

    def run_task(self, request: TaskRequest, feedback=None) -> TestResult:
        start = time.time()
        instruction = self._compose_instruction(request, feedback)
        cmd = self._build_command(instruction)

        try:
            stdout, return_code, timed_out = self._run_streaming(cmd, request.chat_id)
        except FileNotFoundError:
            return TestResult(
                status=TaskStatus.ERROR,
                summary=f"未找到 kiro-cli 可执行文件: {self.kiro_bin}",
                duration_s=self._timed(start),
            )

        if timed_out:
            return TestResult(
                status=TaskStatus.ERROR,
                summary=f"Kiro 任务超时(>{self.timeout_s}s)",
                logs=stdout,
                duration_s=self._timed(start),
            )

        status, verdict_summary = self._interpret(stdout, return_code)
        authored = self._parse_test_file(stdout)
        return TestResult(
            status=status,
            summary=verdict_summary,
            logs=stdout,
            exit_code=return_code,
            duration_s=self._timed(start),
            meta={
                "agent": self.name,
                "agent_config": self.agent_config or "",
                "verdict_source": "kiro_stdout_marker",
                "authored_test": authored or "",
            },
        )

    def _run_streaming(self, cmd: List[str], chat_id: Optional[str] = None):
        """运行 kiro-cli,并把它的输出**实时**打到终端,同时完整捕获。

        返回 (完整stdout文本, 退出码, 是否超时)。
        进程会登记到取消表,支持从飞书发"停止"中途终止。
        """
        import sys
        import threading

        from scheduler.cancel import registry

        proc = subprocess.Popen(
            cmd,
            cwd=self.working_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,   # 合并 stderr,顺序更真实
            text=True,
            bufsize=1,                  # 行缓冲,尽量实时
        )
        if chat_id:
            registry.add(chat_id, proc)

        timed_out = {"v": False}

        def _kill_on_timeout():
            timed_out["v"] = True
            try:
                proc.kill()
            except Exception:
                pass

        timer = threading.Timer(self.timeout_s, _kill_on_timeout)
        timer.start()

        lines: List[str] = []
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line)
                sys.stdout.write("    [kiro] " + line)
                sys.stdout.flush()
            proc.wait()
        finally:
            timer.cancel()
            if chat_id:
                registry.remove(chat_id, proc)

        return "".join(lines), proc.returncode, timed_out["v"]

    # Kiro 需在 stdout 末尾输出这两行,代码据此判定(而非只看退出码)
    _VERDICT_RE = re.compile(r"KIRO_TEST_VERDICT:\s*(PASS|FAIL|BLOCKED)", re.IGNORECASE)
    _SUMMARY_RE = re.compile(r"KIRO_TEST_SUMMARY:\s*(.+)")
    # Kiro 新建的用例文件路径(系统据此统一跑测试 + 出 HTML 报告)
    _FILE_RE = re.compile(r"KIRO_TEST_FILE:\s*([^\s]+\.py)")

    @staticmethod
    def _strip_ansi(s: str) -> str:
        return re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", s)

    def _parse_test_file(self, stdout: str) -> Optional[str]:
        m = self._FILE_RE.search(self._strip_ansi(stdout))
        if not m:
            return None
        path = m.group(1).strip().strip("`\"'")
        return path

    def _interpret(self, stdout: str, return_code: int):
        """解析 Kiro 的结构化判定;没有判定标记时,不轻信退出码。"""
        m = self._VERDICT_RE.search(stdout)
        sm = self._SUMMARY_RE.search(stdout)
        summary_text = sm.group(1).strip() if sm else ""

        if not m:
            # 没有明确判定标记 —— 说明 Kiro 没真正完成测试(常见:没有
            # 设备/Appium 而空转退出)。绝不报 PASSED,标记为无法确认。
            return (
                TaskStatus.ERROR,
                "无法确认结果:Kiro 未输出 KIRO_TEST_VERDICT 判定标记"
                "(常见原因:Appium/设备未就绪,未真正执行 app 测试)。"
                + (f" Kiro 说明:{summary_text}" if summary_text else ""),
            )

        verdict = m.group(1).upper()
        mapping = {
            "PASS": TaskStatus.PASSED,
            "FAIL": TaskStatus.FAILED,
            "BLOCKED": TaskStatus.ERROR,  # 环境受阻,非用例失败
        }
        status = mapping.get(verdict, TaskStatus.ERROR)
        prefix = {"PASS": "测试通过", "FAIL": "测试失败", "BLOCKED": "执行受阻"}[verdict]
        return status, (f"{prefix}:{summary_text}" if summary_text else prefix)

    # 数据库相关信号:数据库/字段/SQL/库;或"英文标识符+表"(如 xxx_yyy表)
    _DB_SIGNAL_RE = re.compile(r"(数据库|字段|SQL|sql|[A-Za-z_][A-Za-z0-9_]*表)")

    @classmethod
    def _needs_db(cls, instruction: str) -> bool:
        return bool(cls._DB_SIGNAL_RE.search(instruction or ""))

    @classmethod
    def _compose_instruction(cls, request: TaskRequest, feedback=None) -> str:
        """把结构化请求拼成给 Kiro 的清晰指令。

        核心策略:Kiro 只负责"写一个 pytest 用例文件",真正的运行与出 HTML 报告
        由系统的 PytestRunner 统一完成(这样临场路和现成脚本路产出同一种报告)。
        feedback 非空时为"修正轮":让 Kiro 看着上一轮失败现场(含截图)改对。
        """
        platforms = "、".join(request.platforms) or "android"
        extra = ""
        if request.params:
            kv = ", ".join(f"{k}={v}" for k, v in request.params.items())
            extra = f"(参数: {kv})"

        # ===== 修正轮:给 Kiro 装上"眼睛"——看失败截图自己改 =====
        if feedback is not None:
            shots = "\n".join(f"    {p}" for p in feedback.screenshots) or "    (无)"
            dumps = "\n".join(f"    {p}" for p in feedback.element_dumps) or "    (无)"
            logs = (feedback.failure_logs or "")[-1500:]
            return (
                f"你上一版用例文件 `{feedback.prev_test_file}` 运行**失败了**(第 {feedback.iteration} 次修正)。\n"
                f"原始需求:{request.instruction}{extra}(平台: {platforms})\n\n"
                f"失败摘要:{feedback.failure_summary}\n"
                f"关键失败日志:\n{logs}\n\n"
                f"【重要】失败那一刻的**界面截图**(请务必先用 read 工具的 Image 模式打开看清楚再改):\n{shots}\n"
                f"失败那一刻的界面元素快照(text_elements,带坐标):\n{dumps}\n\n"
                f"请**看图分析失败原因**(常见:点错了元素——比如把说明性文字'应用内购买'当按钮、"
                f"金色按钮没有文字需按截图里的位置/价格文本定位;或把页面提示语里的'成功'误判为支付成功),"
                f"然后**修正同一个文件 `{feedback.prev_test_file}`**(覆盖)。\n"
                f"约束同前:复用 conftest 的 `app`/`step` 夹具;只读代码+写文件,不要自己跑测试或执行 shell。\n"
                f"改完后再次输出一行:\n"
                f"  KIRO_TEST_FILE: {feedback.prev_test_file}"
            )

        # ===== 首轮:从零写用例 =====
        # 规则:仅当需求出现"数据库相关字样"才允许查库;否则不要碰数据库。
        # 相关字样 = "数据库" / "字段" / "SQL" / "表名+表"(如 hi_subscription_user表),
        # 但排除"列表/表单"这类(它们"表"前不是英文标识符)。
        if cls._needs_db(request.instruction):
            db_rule = (
                "本需求涉及数据库校验:可使用 `db` 夹具做只读查询并断言,"
                "例如 `db.query(\"库名\", \"SELECT ...\")`;库名见 config 的 databases 段,"
                "`db.describe()` 可列出可用库。请同时做界面校验与数据库校验。"
            )
        else:
            db_rule = "本需求不涉及数据库:不要查询任何数据库,只做 app 界面层面的校验。"
        return (
            f"目标平台: {platforms}。需求:{request.instruction}{extra}\n"
            f"请在 tests/ 目录**新建一个 pytest 用例文件**(文件名 test_<英文主题>.py)来覆盖该需求。\n"
            f"严格遵循 .kiro/steering/appium-testing.md 的规范:\n"
            f"  - 复用 conftest 的 `app` 夹具拿到已连接的 Appium 会话(不要自己写连接代码);\n"
            f"  - 用 `step` 夹具记录分步日志(进入哪步、下一步做什么);\n"
            f"  - 因 no_reset=True,用例开头先导航到已知起点;\n"
            f"  - 用 find_texts()/clickable_elements()/text_elements()/page_source() 做**运行时动态断言**,"
            f"不需要预先知道坐标或元素 id。\n"
            f"  - {db_rule}\n"
            f"重要:你**只需读代码 + 写这个用例文件**,**不要自己运行测试、不要执行 adb/pytest "
            f"等任何 shell 命令**(运行和出报告由系统完成)。这样也能避免无头模式下命令被拒。\n"
            f"最后必须在标准输出单独输出一行,告诉系统你新建的用例文件路径:\n"
            f"  KIRO_TEST_FILE: tests/<你新建的文件名>.py\n"
            f"请确保该文件能被 pytest 正常收集(import 正确、函数名以 test_ 开头)。"
        )
