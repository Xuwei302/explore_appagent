"""消息处理器 —— 把一条飞书消息走完整条链路。

消息 -> (取消指令?直接终止) -> NLU 解析 -> 分发器(有脚本/无脚本)
     -> 执行 -> 汇报(文本 + HTML 报告)。
"""
from __future__ import annotations

import re

from nlu.parser import IntentParser, strip_mention
from report.formatter import Reply, format_report
from scheduler.cancel import registry
from scheduler.dispatcher import Dispatcher

# 取消/停止指令关键词
_CANCEL_RE = re.compile(r"^(停止|取消|终止|停|stop|cancel|abort)\s*$", re.IGNORECASE)


class MessageHandler:
    def __init__(self, parser: IntentParser, dispatcher: Dispatcher) -> None:
        self.parser = parser
        self.dispatcher = dispatcher

    def handle(self, text: str, sender_id: str, chat_id: str) -> Reply:
        """供 FeishuClient 的 on_message 回调使用,返回文本 + HTML 报告附件。"""
        cleaned = strip_mention(text)

        # 1) 取消指令:终止该会话正在跑的任务
        if _CANCEL_RE.match(cleaned):
            killed = registry.cancel(chat_id)
            if killed > 0:
                return Reply(text=f"⏹️ 已发送终止信号,正在停止当前任务(终止了 {killed} 个进程)。")
            return Reply(text="ℹ️ 当前没有正在运行的任务。")

        # 2) 正常测试请求
        request = self.parser.parse(text, origin=sender_id, chat_id=chat_id)
        result = self.dispatcher.dispatch(request)

        # 若执行过程中被取消,则不发常规报告,只回一条终止提示
        if registry.take_cancelled(chat_id):
            return Reply(text="⏹️ 任务已被取消,未生成完整报告。")

        report_html = result.meta.get("report_html")
        files = [report_html] if report_html else []
        return Reply(
            text=format_report(request, result),
            images=[],
            files=files,
        )
