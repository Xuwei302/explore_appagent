"""入口 —— 组装各层并启动。

用法:
    python3 main.py demo          # 离线 demo:跑几条内置消息,验证整条闭环
    python3 main.py demo "帮我跑一下 demo 冒烟"   # 离线 demo:跑指定一句话
    python3 main.py repl          # 离线交互:手动输入消息
    python3 main.py serve         # 真实飞书长连接(需 config.yaml + lark-oapi)

链路:飞书/Mock -> NLU 解析 -> 二级路由分发 -> 执行(脚本/Agent) -> 汇报。
"""
from __future__ import annotations

import os
import sys
from typing import List, Optional

from agents import create_agent
from config import AppConfig
from gateway import MockFeishuClient, MessageHandler
from nlu import IntentParser
from scheduler import Dispatcher
from runner import PytestRunner
from tasks import build_default_registry

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config", "config.yaml")


def build_handler(config: AppConfig, backend_override: Optional[str] = None) -> MessageHandler:
    registry = build_default_registry()

    backend = backend_override or config.agent.backend
    if backend == "kiro":
        agent = create_agent(
            backend,
            kiro_bin=config.agent.kiro_bin,
            agent_config=config.agent.kiro_agent_config,
            working_dir=config.agent.working_dir or os.path.dirname(__file__),
            trust_all_tools=config.agent.trust_all_tools,
            trust_tools=config.agent.trust_tools,
            timeout_s=config.agent.timeout_s,
        )
    else:
        agent = create_agent(backend)

    parser = IntentParser(registry)
    runner = PytestRunner(
        working_dir=os.path.dirname(__file__),
        python_bin=config.python_bin,
    )
    dispatcher = Dispatcher(
        registry=registry,
        agent=agent,
        runner=runner,
        max_self_heal_iters=config.agent.self_heal_max_iters,
    )
    return MessageHandler(parser=parser, dispatcher=dispatcher)


def run_demo(handler: MessageHandler, messages: Optional[List[str]] = None) -> None:
    messages = messages or [
        "@测试助手 帮我跑一下 demo 冒烟测试",          # -> 命中 demo_smoke,走现成脚本
        "帮我测一下剧集页面剧能不能正常播放,两端都要",   # -> 无现成脚本,走 Agent
    ]
    client = MockFeishuClient(on_message=handler.handle)
    for msg in messages:
        print("=" * 60)
        print(f"[用户] {msg}")
        print("-" * 60)
        print(client.feed(msg))
    print("=" * 60)


def run_repl(handler: MessageHandler) -> None:
    MockFeishuClient(on_message=handler.handle).start()


def run_serve(config: AppConfig, handler: MessageHandler) -> None:
    if not config.feishu.enabled:
        print("[serve] 飞书未启用(config.yaml: feishu.enabled=false)。改用 repl 模式。")
        run_repl(handler)
        return
    from gateway import FeishuClient

    client = FeishuClient(
        app_id=config.feishu.app_id,
        app_secret=config.feishu.app_secret,
        on_message=handler.handle,
        allow_users=config.feishu.allow_users,
        allow_chats=config.feishu.allow_chats,
    )
    print("[serve] 启动飞书长连接...")
    client.start()  # 阻塞


def main(argv: List[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "demo"
    config = AppConfig.load(_CONFIG_PATH)

    if mode == "demo":
        # demo 默认用 mock agent,避免真正递归调用 kiro-cli;
        # 想用真实后端跑 demo:  python3 main.py demo --real "你的指令"
        extra = argv[2:] if len(argv) > 2 else None
        backend_override = None
        if extra and extra[0] == "--real":
            extra = extra[1:] or None
        else:
            backend_override = "mock"
        handler = build_handler(config, backend_override=backend_override)
        run_demo(handler, extra)
    elif mode == "repl":
        handler = build_handler(config)
        run_repl(handler)
    elif mode == "serve":
        handler = build_handler(config)
        run_serve(config, handler)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
