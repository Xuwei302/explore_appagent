"""飞书接入层 —— 长连接(WebSocket)客户端骨架。

用飞书自建应用 + 长连接模式接收消息事件,无需公网 IP / 反向代理,
适合部署在 Mac mini / 内网工作站。

真实接入依赖官方 SDK `lark-oapi`(见 requirements.txt),核心流程:
    1. 用 app_id / app_secret 建立长连接 WsClient
    2. 注册 im.message.receive_v1 事件回调
    3. 过滤出 @机器人 的消息,做白名单鉴权
    4. 交给 on_message 回调处理,并通过 reply() 回执

本文件提供稳定的接口与一个可离线运行的 MockFeishuClient,
便于在没有飞书凭证时跑通整条链路(demo)。
"""
from __future__ import annotations

from typing import Callable, List, Optional

from report.formatter import Reply

# 收到一条消息时的回调签名:(text, sender_id, chat_id) -> Reply(文本+图片)
MessageCallback = Callable[[str, str, str], Reply]


class BaseFeishuClient:
    """飞书客户端抽象。"""

    def __init__(
        self,
        on_message: MessageCallback,
        allow_users: Optional[List[str]] = None,
        allow_chats: Optional[List[str]] = None,
    ) -> None:
        self.on_message = on_message
        # 白名单:为空表示不限制(仅建议在本地 demo 时为空)
        self.allow_users = set(allow_users or [])
        self.allow_chats = set(allow_chats or [])

    def authorized(self, sender_id: str, chat_id: str) -> bool:
        """白名单鉴权 —— 安全关键:防止群里任何人触发本机执行。"""
        if self.allow_users and sender_id not in self.allow_users:
            return False
        if self.allow_chats and chat_id not in self.allow_chats:
            return False
        return True

    def start(self) -> None:
        raise NotImplementedError

    def reply(self, chat_id: str, text: str) -> None:
        raise NotImplementedError

    def upload_image(self, path: str) -> Optional[str]:
        """上传图片素材,返回 image_key(失败截图回执用)。"""
        raise NotImplementedError


class FeishuClient(BaseFeishuClient):
    """基于 lark-oapi 长连接(WebSocket)的真实实现。

    需要安装 lark-oapi(见 requirements.txt)。长连接模式无需公网 IP。
    依赖的事件权限:在飞书开放平台为应用开通 `im.message.receive_v1`
    事件订阅,并授予 `im:message`(发消息)等权限。
    """

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        on_message: MessageCallback,
        allow_users: Optional[List[str]] = None,
        allow_chats: Optional[List[str]] = None,
        async_handle: bool = True,
    ) -> None:
        super().__init__(on_message, allow_users, allow_chats)
        self.app_id = app_id
        self.app_secret = app_secret
        # 测试任务可能耗时很久,默认在子线程里处理,避免阻塞 WS 事件循环
        # 导致飞书重复投递事件。
        self.async_handle = async_handle
        self._ws = None
        self._api = None
        self._seen_message_ids: "set[str]" = set()

    # --- 懒加载 lark-oapi,缺失时给出清晰报错 ---
    @staticmethod
    def _lark():
        try:
            import lark_oapi as lark
            return lark
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "未安装 lark-oapi,请先执行: pip install lark-oapi"
            ) from e

    def _api_client(self):
        if self._api is None:
            lark = self._lark()
            self._api = (
                lark.Client.builder()
                .app_id(self.app_id)
                .app_secret(self.app_secret)
                .build()
            )
        return self._api

    @staticmethod
    def _extract_text(message) -> str:
        """从消息体中解析纯文本(去掉 @ 提及占位符)。"""
        import json
        import re

        try:
            content = json.loads(message.content or "{}")
        except (ValueError, TypeError):
            return ""
        text = content.get("text", "") if isinstance(content, dict) else ""
        # 飞书文本里 @ 会变成 @_user_1 这类占位符,去掉
        return re.sub(r"@_user_\d+", "", text).strip()

    def _handle_event(self, data) -> None:
        """im.message.receive_v1 回调主体。"""
        try:
            message = data.event.message
            chat_id = message.chat_id
            sender = data.event.sender.sender_id.open_id
            message_id = getattr(message, "message_id", None)
            msg_type = getattr(message, "message_type", "text")
            chat_type = getattr(message, "chat_type", "?")
            print(
                f"[收到事件] chat_type={chat_type} msg_type={msg_type} "
                f"sender={sender} chat_id={chat_id} mid={message_id}"
            )

            # 简单去重:同一条消息只处理一次
            if message_id:
                if message_id in self._seen_message_ids:
                    print("  -> 跳过:重复消息")
                    return
                self._seen_message_ids.add(message_id)

            # 只处理文本消息
            if msg_type != "text":
                print(f"  -> 跳过:非文本消息(msg_type={msg_type})")
                return

            if not self.authorized(sender, chat_id):
                print("  -> 拒绝:不在白名单")
                self.reply(chat_id, "[拒绝] 你不在该测试网关的白名单内。")
                return

            text = self._extract_text(message)
            print(f"  -> 解析文本: {text!r}")
            if not text:
                print("  -> 跳过:空文本")
                return

            # 白名单为空时,在回执里附上身份信息,方便回填 allow_users/allow_chats
            ident = ""
            if not self.allow_users and not self.allow_chats:
                ident = (
                    f"\n\n[身份信息] open_id={sender}  chat_id={chat_id}"
                    f"\n(把它们填进 config.yaml 的白名单后更安全)"
                )

            print("  -> 开始处理(可能耗时)...")
            reply = self.on_message(text, sender, chat_id)
            if reply and reply.text:
                print("  -> 回执发送中...")
                self.reply(chat_id, reply.text + ident)
                print("  -> 回执已发送")
            # 随附截图(若有)
            for img in (reply.images if reply else []):
                print(f"  -> 上传截图: {img}")
                self.send_image(chat_id, img)
            # 随附 HTML 测试报告(截图已内嵌)
            for f in (reply.files if reply else []):
                print(f"  -> 上传报告: {f}")
                self.send_file(chat_id, f)
        except Exception as e:  # 防止单条异常拖垮长连接
            import traceback
            print("[网关异常]", e)
            traceback.print_exc()
            try:
                self.reply(data.event.message.chat_id, f"[网关异常] {e}")
            except Exception:
                pass

    def start(self) -> None:
        """建立长连接并阻塞监听。"""
        lark = self._lark()

        def _on_msg(data) -> None:
            if self.async_handle:
                import threading

                threading.Thread(
                    target=self._handle_event, args=(data,), daemon=True
                ).start()
            else:
                self._handle_event(data)

        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(_on_msg)
            .build()
        )
        self._ws = lark.ws.Client(
            self.app_id,
            self.app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.INFO,
        )
        self._ws.start()  # 阻塞,长连接保持运行

    def reply(self, chat_id: str, text: str) -> None:
        """通过 im.message.create 发送文本回复。"""
        import json

        from lark_oapi.api.im.v1 import (
            CreateMessageRequest,
            CreateMessageRequestBody,
        )

        req = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("text")
                .content(json.dumps({"text": text}))
                .build()
            )
            .build()
        )
        resp = self._api_client().im.v1.message.create(req)
        if not resp.success():
            # 不抛异常,避免拖垮长连接;打印便于排查
            print(
                f"[FeishuClient] 回复失败 code={resp.code} msg={resp.msg} "
                f"log_id={getattr(resp, 'get_log_id', lambda: '')()}"
            )

    def upload_image(self, path: str) -> Optional[str]:
        """上传图片素材,返回 image_key(失败截图回执用)。"""
        from lark_oapi.api.im.v1 import (
            CreateImageRequest,
            CreateImageRequestBody,
        )

        with open(path, "rb") as f:
            req = (
                CreateImageRequest.builder()
                .request_body(
                    CreateImageRequestBody.builder()
                    .image_type("message")
                    .image(f)
                    .build()
                )
                .build()
            )
            resp = self._api_client().im.v1.image.create(req)
        if resp.success() and resp.data:
            return resp.data.image_key
        print(f"[FeishuClient] 图片上传失败 code={resp.code} msg={resp.msg}")
        return None

    def send_image(self, chat_id: str, path: str) -> None:
        """上传本地图片并作为图片消息发送到会话。"""
        import json
        import os

        if not os.path.exists(path):
            print(f"[FeishuClient] 截图不存在,跳过: {path}")
            return
        image_key = self.upload_image(path)
        if not image_key:
            return

        from lark_oapi.api.im.v1 import (
            CreateMessageRequest,
            CreateMessageRequestBody,
        )

        req = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("image")
                .content(json.dumps({"image_key": image_key}))
                .build()
            )
            .build()
        )
        resp = self._api_client().im.v1.message.create(req)
        if not resp.success():
            print(f"[FeishuClient] 图片消息发送失败 code={resp.code} msg={resp.msg}")

    def send_file(self, chat_id: str, path: str) -> None:
        """上传本地文件(如 HTML 报告)并作为文件消息发送到会话。"""
        import json
        import os

        if not os.path.exists(path):
            print(f"[FeishuClient] 报告文件不存在,跳过: {path}")
            return

        from lark_oapi.api.im.v1 import (
            CreateFileRequest,
            CreateFileRequestBody,
            CreateMessageRequest,
            CreateMessageRequestBody,
        )

        file_name = os.path.basename(path)
        with open(path, "rb") as f:
            up = (
                CreateFileRequest.builder()
                .request_body(
                    CreateFileRequestBody.builder()
                    .file_type("stream")          # 通用二进制/文档类型
                    .file_name(file_name)
                    .file(f)
                    .build()
                )
                .build()
            )
            up_resp = self._api_client().im.v1.file.create(up)
        if not (up_resp.success() and up_resp.data):
            print(f"[FeishuClient] 报告上传失败 code={up_resp.code} msg={up_resp.msg}")
            return
        file_key = up_resp.data.file_key

        req = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("file")
                .content(json.dumps({"file_key": file_key}))
                .build()
            )
            .build()
        )
        resp = self._api_client().im.v1.message.create(req)
        if not resp.success():
            print(f"[FeishuClient] 报告消息发送失败 code={resp.code} msg={resp.msg}")


class MockFeishuClient(BaseFeishuClient):
    """离线模拟客户端:从本地输入喂消息,把回复打印到控制台。

    用于在没有飞书凭证时验证整条链路(意图解析 -> 分流 -> 执行 -> 汇报)。
    """

    def feed(self, text: str, sender_id: str = "local_user", chat_id: str = "local_chat") -> str:
        if not self.authorized(sender_id, chat_id):
            return "[拒绝] 该用户/群不在白名单内。"
        reply = self.on_message(text, sender_id, chat_id)
        out = reply.text
        if reply.images:
            out += "\n[随附截图]\n" + "\n".join(f"  - {p}" for p in reply.images)
        if reply.files:
            out += "\n[随附报告]\n" + "\n".join(f"  - {p}" for p in reply.files)
        return out

    def start(self) -> None:
        print("[MockFeishuClient] 进入交互模式,输入消息(空行退出):")
        while True:
            try:
                line = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                break
            print(self.feed(line))

    def reply(self, chat_id: str, text: str) -> None:
        print(f"[reply->{chat_id}]\n{text}")

    def send_image(self, chat_id: str, path: str) -> None:
        print(f"[mock send image -> {chat_id}] {path}")

    def send_file(self, chat_id: str, path: str) -> None:
        print(f"[mock send file -> {chat_id}] {path}")

    def upload_image(self, path: str) -> Optional[str]:
        print(f"[mock upload image] {path}")
        return "mock_image_key"
