"""pytest 共享夹具 + pytest-html 截图内嵌钩子 + 分步日志。

- `app` 夹具:按 config/config.yaml 的 device 段连接真机,用例结束自动退出会话。
- `step` 夹具:分步日志器。每调用一次记一步,日志会:
    1) 实时打印到控制台(本地跑 pytest 时可见);
    2) 进入 pytest-html 报告的「Captured log」;
    3) 作为「测试步骤」文本块内嵌进报告(随报告发到飞书)。
- pytest-html 钩子:每个用例结束时把当前界面截图内嵌进 HTML 报告。
"""
from __future__ import annotations

import logging
import os
import re

import pytest

from config import AppConfig
from runner.appium_driver import AppiumDriver, DeviceCapabilities

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

logger = logging.getLogger("apptest")


class StepLogger:
    """分步日志器:step("进入账号页") -> 记录并打印「步骤N: ...」。"""

    def __init__(self, node) -> None:
        self.node = node
        self.n = 0
        node._steps = []

    def __call__(self, msg: str) -> None:
        self.n += 1
        line = f"步骤{self.n}: {msg}"
        logger.info(line)
        self.node._steps.append(line)


@pytest.fixture()
def step(request) -> StepLogger:
    return StepLogger(request.node)


@pytest.fixture(scope="session")
def app_config() -> AppConfig:
    return AppConfig.load(os.path.join(_ROOT, "config", "config.yaml"))


@pytest.fixture()
def payment(app_config: AppConfig):
    """三方支付(Stripe)测试卡。仅 Stripe 测试模式有效。"""
    return app_config.payment


@pytest.fixture()
def db(app_config: AppConfig):
    """测试环境数据库只读访问。用法: db.query("user_db", "SELECT ...")。

    仅在需求涉及"数据库校验"时使用;未配置数据库时调用会报清晰错误。
    """
    from db.client import DBClient

    client = DBClient(app_config.databases, read_only=True)
    try:
        yield client
    finally:
        client.dispose()


@pytest.fixture(scope="session")
def _driver(app_config: AppConfig):
    """整轮测试复用同一个 Appium 会话(单机更稳、更快,避免频繁建会话崩溃)。"""
    dev = app_config.device
    caps = DeviceCapabilities(
        platform=dev.platform,
        device_name=dev.device_name,
        udid=dev.udid,
        app_package=dev.app_package,
        app_activity=dev.app_activity,
        no_reset=dev.no_reset,
    )
    driver = AppiumDriver(dev.appium_server)
    driver.start(caps)
    try:
        yield driver
    finally:
        driver.quit()


@pytest.fixture()
def app(_driver, request):
    """返回复用的会话驱动,并登记到 node 供报告钩子截图。"""
    request.node._app_driver = _driver
    return _driver


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """把分步日志 + 当前界面截图内嵌进 pytest-html 报告。"""
    outcome = yield
    report = outcome.get_result()
    if report.when != "call":
        return
    try:
        import html as _html

        from pytest_html import extras
    except ImportError:
        return
    extra = list(getattr(report, "extras", []))

    # 1) 分步日志作为内联 HTML 块(直接显示在报告里)
    steps = getattr(item, "_steps", None)
    if steps:
        block = "<pre style='white-space:pre-wrap'>测试步骤:\n" + _html.escape(
            "\n".join(steps)
        ) + "</pre>"
        extra.append(extras.html(block))

    # 2) 当前界面截图(base64 内嵌)
    driver = getattr(item, "_app_driver", None)
    if driver is not None:
        try:
            png_b64 = driver.driver.get_screenshot_as_base64()
            extra.append(extras.image(png_b64, mime_type="image/png", extension="png"))
        except Exception:
            pass

    # 3) 失败时:把"失败现场"(截图 + 元素快照)落盘到 artifacts/_loop,
    #    供"闭环自修正"把它喂回给 Kiro 看图改错。
    if report.failed and driver is not None:
        try:
            import json
            loop_dir = os.path.join(_ROOT, "artifacts", "_loop")
            os.makedirs(loop_dir, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", item.nodeid)[-80:]
            driver.screenshot(os.path.join(loop_dir, f"{safe}.png"))
            scene = {
                "nodeid": item.nodeid,
                "activity": driver.current_activity(),
                "texts": driver.find_texts()[:60],
                "clickables": driver.clickable_elements(),
                "text_elements": driver.text_elements(),
            }
            with open(os.path.join(loop_dir, f"{safe}.json"), "w", encoding="utf-8") as f:
                json.dump(scene, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    report.extras = extra
