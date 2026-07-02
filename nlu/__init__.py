"""nlu 包:自然语言意图解析。"""
from .parser import IntentParser, detect_platforms, strip_mention

__all__ = ["IntentParser", "detect_platforms", "strip_mention"]
