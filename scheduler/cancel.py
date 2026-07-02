"""取消登记表 —— 让"正在运行的测试任务"可以从外部(如飞书发"停止")终止。

后台每条飞书消息在独立线程里处理,真正耗时的是子进程(Kiro 的 kiro-cli、
或 pytest)。本登记表按 chat_id 记录这些子进程,收到取消指令时杀掉它们。
"""
from __future__ import annotations

import threading
from typing import Dict, Set


class CancelRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: Dict[str, Set] = {}        # chat_id -> set(Popen)
        self._cancelled: Set[str] = set()        # 本轮被取消的 chat

    def add(self, chat_id: str, proc) -> None:
        if not chat_id:
            return
        with self._lock:
            self._procs.setdefault(chat_id, set()).add(proc)

    def remove(self, chat_id: str, proc) -> None:
        if not chat_id:
            return
        with self._lock:
            s = self._procs.get(chat_id)
            if s:
                s.discard(proc)
                if not s:
                    self._procs.pop(chat_id, None)

    def is_running(self, chat_id: str) -> bool:
        with self._lock:
            return bool(self._procs.get(chat_id))

    def cancel(self, chat_id: str) -> int:
        """杀掉该 chat 正在跑的所有子进程,返回杀掉的数量。"""
        with self._lock:
            procs = list(self._procs.get(chat_id, set()))
            if procs:
                self._cancelled.add(chat_id)
        killed = 0
        for p in procs:
            try:
                p.kill()
                killed += 1
            except Exception:
                pass
        return killed

    def take_cancelled(self, chat_id: str) -> bool:
        """读取并清除"该 chat 是否刚被取消"的标记(供原任务线程判断)。"""
        with self._lock:
            if chat_id in self._cancelled:
                self._cancelled.discard(chat_id)
                return True
            return False


# 全局单例
registry = CancelRegistry()
