"""NLU 意图解析 —— 把一句话变成结构化的 TaskRequest。

两种策略:
1. keyword 兜底(默认):用任务注册表里的关键词做粗匹配,零依赖、可离线跑。
2. LLM 解析(可选):接你选的多模态/文本大模型做 function-calling 式解析,
   更鲁棒。这里留出 `IntentParser` 钩子,默认走兜底,接了模型再切换。

注意:LLM 在这里只负责"翻译意图",绝不直接生成 shell 命令 —— 实际执行的
永远是审核过的预定义任务,或经受限 agent 配置约束的 Kiro。
"""
from __future__ import annotations

import re
from typing import List, Optional

from agents.base import TaskRequest
from tasks.registry import TaskRegistry

_PLATFORM_HINTS = {
    "android": ["android", "安卓", "安卓端", "两端", "双端", "全部", "ios+android"],
    "ios": ["ios", "苹果", "iphone", "ipad", "两端", "双端", "全部"],
}


def detect_platforms(text: str) -> List[str]:
    lowered = text.lower()
    found: List[str] = []
    if any(h in lowered for h in ["两端", "双端", "全部", "ios+android"]):
        return ["android", "ios"]
    for plat, hints in _PLATFORM_HINTS.items():
        if any(h in lowered for h in hints):
            found.append(plat)
    return found or ["android"]


def strip_mention(text: str) -> str:
    """去掉飞书 @机器人 的提及片段。"""
    return re.sub(r"@\S+\s*", "", text).strip()


class IntentParser:
    """意图解析器。默认 keyword 兜底;传入 llm 时优先用 LLM。"""

    def __init__(self, registry: TaskRegistry, llm=None) -> None:
        self.registry = registry
        self.llm = llm  # 可选:实现 .parse(text, task_catalog)->dict 的对象

    def parse(self, raw_text: str, origin: Optional[str] = None,
              chat_id: Optional[str] = None) -> TaskRequest:
        text = strip_mention(raw_text)
        platforms = detect_platforms(text)

        if self.llm is not None:
            structured = self._parse_with_llm(text)
            if structured is not None:
                return TaskRequest(
                    instruction=text,
                    task_id=structured.get("task_id"),
                    platforms=structured.get("platforms") or platforms,
                    params=structured.get("params") or {},
                    origin=origin,
                    chat_id=chat_id,
                )

        # 兜底:关键词匹配预定义任务
        spec = self.registry.match_by_keyword(text)
        return TaskRequest(
            instruction=text,
            task_id=spec.task_id if spec else None,
            platforms=platforms,
            origin=origin,
            chat_id=chat_id,
        )

    def _parse_with_llm(self, text: str) -> Optional[dict]:
        """用 LLM 把自然语言解析成 {task_id, platforms, params}。

        约定 self.llm.parse(text, catalog) 返回该结构;catalog 是任务清单。
        接入失败则返回 None,自动回退到关键词兜底。
        """
        try:
            return self.llm.parse(text, self.registry.describe())
        except Exception:
            return None
