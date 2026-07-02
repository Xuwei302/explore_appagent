"""汇报层 —— 把统一的 TestResult 格式化成飞书可读的回执文本。

骨架先做纯文本;接入飞书后可升级为富文本卡片(interactive card),
失败时附带截图(upload_image 拿到的 image_key)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from agents.base import TaskRequest, TaskStatus, TestResult

# 匹配 ANSI 转义序列(颜色 \x1b[..m、光标控制 \x1b[?25l、OSC 等)
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")


def strip_ansi(text: str) -> str:
    """去掉终端 ANSI 控制码,避免在飞书里显示成乱码。"""
    return _ANSI_RE.sub("", text)


@dataclass
class Reply:
    """一次回执:文本 + 随附图片 + 随附文件(本地路径)。"""

    text: str
    images: List[str] = field(default_factory=list)
    files: List[str] = field(default_factory=list)

_STATUS_ICON = {
    TaskStatus.PASSED: "✅",
    TaskStatus.FAILED: "❌",
    TaskStatus.ERROR: "⚠️",
    TaskStatus.SKIPPED: "⏭️",
}

_ROUTE_LABEL = {
    "predefined_script": "现成脚本(快路径)",
    "agent_adhoc": "Agent 临场执行",
}


def format_report(request: TaskRequest, result: TestResult, max_log_chars: int = 800) -> str:
    icon = _STATUS_ICON.get(result.status, "•")
    title = result.meta.get("title") or request.instruction[:40]
    route = _ROUTE_LABEL.get(result.meta.get("route", ""), result.meta.get("route", "-"))
    platforms = "、".join(request.platforms)

    lines = [
        f"{icon} 测试结果:{result.status.value.upper()}",
        f"任务:{title}",
        f"平台:{platforms}",
        f"路由:{route}",
        f"耗时:{result.duration_s}s",
    ]
    if result.summary:
        lines.append(f"摘要:{strip_ansi(result.summary)}")
    if result.meta.get("self_heal"):
        lines.append(f"自修正:{result.meta['self_heal']}")

    report_html = result.meta.get("report_html")

    if report_html:
        # 有 HTML 报告(内嵌截图+完整日志)就不再贴原始日志,保持飞书消息干净
        lines.append("📄 详见附件 HTML 报告(内嵌截图与分步日志)")
        lines.append(f"本地路径:file://{report_html}")
    else:
        # 没有报告(如 Kiro 未产出用例文件 / 框架错误)才附精简日志
        if result.logs:
            log_tail = _clean_log(result.logs)
            if len(log_tail) > max_log_chars:
                log_tail = "...(截断)\n" + log_tail[-max_log_chars:]
            if log_tail:
                lines.append("日志:\n" + log_tail)
        if result.artifacts:
            lines.append("产物:" + ", ".join(result.artifacts))

    return "\n".join(lines)


# 过滤掉对用户无意义的噪音行(pytest/urllib3 样板)
_NOISE_RE = re.compile(
    r"(NotOpenSSLWarning|urllib3|warnings\.warn|-- Docs:|generated xml file"
    r"|Generated html report|short test summary info|^=+\s|^-+\s*$)"
)


def _clean_log(text: str) -> str:
    out = []
    for line in strip_ansi(text).splitlines():
        s = line.rstrip()
        if not s.strip():
            continue
        if _NOISE_RE.search(s):
            continue
        out.append(s)
    return "\n".join(out).strip()
