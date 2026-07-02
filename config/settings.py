"""配置加载 —— 集中管理飞书凭证、agent 后端、白名单、设备等。

支持从 YAML 文件加载;未安装 PyYAML 或文件缺失时回退到内置默认值
(默认即 demo 安全模式:mock 飞书 + 不放开全部工具)。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class FeishuConfig:
    enabled: bool = False              # False => 用 MockFeishuClient(离线 demo)
    app_id: str = ""
    app_secret: str = ""
    allow_users: List[str] = field(default_factory=list)
    allow_chats: List[str] = field(default_factory=list)


@dataclass
class AgentConfig:
    backend: str = "kiro"              # kiro / droidrun / ...
    kiro_bin: str = "kiro-cli"
    kiro_agent_config: str = "app-test-agent"
    working_dir: Optional[str] = None
    trust_all_tools: bool = False      # 安全默认:不全放开
    trust_tools: List[str] = field(default_factory=lambda: ["read", "code", "shell"])
    timeout_s: int = 1800
    # 闭环自修正最多迭代次数(每次 = 一次 Kiro 调用,消耗 credits;0/1=不重试)
    self_heal_max_iters: int = 3


@dataclass
class DeviceConfig:
    """被测设备 + app 信息(Android 真机)。"""

    platform: str = "android"
    device_name: str = "Android"
    udid: Optional[str] = None              # adb 序列号(adb devices 可看)
    app_package: Optional[str] = None       # 被测 app 包名
    app_activity: Optional[str] = None       # 启动 Activity
    appium_server: str = "http://127.0.0.1:4723"
    no_reset: bool = True


@dataclass
class PaymentConfig:
    """三方支付(Stripe)测试卡 —— 仅 Stripe 测试模式下有效。

    4242 4242 4242 4242 是 Stripe 官方测试卡,非真实银行卡。
    """

    provider: str = "stripe"
    email: str = ""
    card_number: str = ""
    card_cvc: str = ""
    card_exp_month: str = ""
    card_exp_year: str = ""


@dataclass
class DBConn:
    """单个数据库连接配置。可直接给 url,或给分量由系统拼 SQLAlchemy URL。"""

    type: str = "mysql"             # mysql / postgresql / sqlite
    host: str = ""
    port: int = 3306
    user: str = ""
    password: str = ""
    database: str = ""
    url: str = ""                    # 若填了 url 则优先用它(覆盖上面分量)
    description: str = ""            # 备注:这个库是干嘛的(便于 Kiro 选库)

    def sqlalchemy_url(self):
        """构造连接 URL。用 SQLAlchemy 的 URL.create:**密码原样传入**,
        由它内部安全处理,不做手动转义,也不会改变你的真实密码(带 @ * 等照常)。"""
        if self.url:
            return self.url
        if self.type == "sqlite":
            return f"sqlite:///{self.database}"
        from sqlalchemy import URL
        driver = {
            "mysql": "mysql+pymysql",
            "postgresql": "postgresql+psycopg2",
            "postgres": "postgresql+psycopg2",
        }.get(self.type, self.type)
        return URL.create(
            driver,
            username=self.user,
            password=self.password,   # 原始密码,原样传给数据库
            host=self.host,
            port=self.port,
            database=self.database,
        )


@dataclass
class AppConfig:
    feishu: FeishuConfig = field(default_factory=FeishuConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    device: DeviceConfig = field(default_factory=DeviceConfig)
    payment: PaymentConfig = field(default_factory=PaymentConfig)
    # 多个 app 测试环境数据库:name -> DBConn
    databases: Dict[str, "DBConn"] = field(default_factory=dict)
    python_bin: str = "python3"

    @staticmethod
    def load(path: Optional[str] = None) -> "AppConfig":
        """从 YAML 加载;失败则返回默认配置。"""
        if not path or not os.path.exists(path):
            return AppConfig()
        try:
            import yaml  # 延迟导入,缺失也不影响 demo
        except ImportError:
            return AppConfig()

        with open(path, "r", encoding="utf-8") as f:
            data: Dict[str, Any] = yaml.safe_load(f) or {}

        feishu = FeishuConfig(**(data.get("feishu") or {}))
        agent = AgentConfig(**(data.get("agent") or {}))
        device = DeviceConfig(**(data.get("device") or {}))
        payment = PaymentConfig(**(data.get("payment") or {}))
        databases = {
            name: DBConn(**(conf or {}))
            for name, conf in (data.get("databases") or {}).items()
        }
        return AppConfig(
            feishu=feishu,
            agent=agent,
            device=device,
            payment=payment,
            databases=databases,
            python_bin=data.get("python_bin", "python3"),
        )
