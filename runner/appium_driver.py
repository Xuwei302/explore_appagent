"""Appium 驱动封装 —— 中立的"手"这一层(Android / UiAutomator2 真实实现)。

这一层只依赖 Appium(开源行业标准),与具体 agent 无关 —— 无论大脑是
Kiro 还是 Droidrun,操作设备都走这里。

混合方式:同时提供 *截图* 和 *界面元素树(page_source)*,靠文本结构精准
定位 + 视觉辅助判断,比纯像素坐标更可靠,且无需额外的专用视觉模型。

前置:
- Appium Server 已启动(默认 http://127.0.0.1:4723);
- 已装 uiautomator2 驱动;adb 能看到设备。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class DeviceCapabilities:
    """启动会话所需的能力配置。"""

    platform: str = "android"
    device_name: str = "Android"
    udid: Optional[str] = None              # adb 序列号,多设备时必填
    app_package: Optional[str] = None       # 已安装 app 的包名
    app_activity: Optional[str] = None      # 启动 Activity
    app: Optional[str] = None               # 或直接给 .apk 路径
    automation_name: str = "UiAutomator2"
    no_reset: bool = True                   # 真机已装 app,默认不清数据
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_options(self):
        """转成 Appium v5 的 UiAutomator2Options。"""
        from appium.options.android import UiAutomator2Options

        caps: Dict[str, Any] = {
            "platformName": "Android",
            "appium:automationName": self.automation_name,
            "appium:deviceName": self.device_name,
            "appium:noReset": self.no_reset,
            "appium:newCommandTimeout": 300,
        }
        if self.udid:
            caps["appium:udid"] = self.udid
        if self.app:
            caps["appium:app"] = self.app
        if self.app_package:
            caps["appium:appPackage"] = self.app_package
        if self.app_activity:
            caps["appium:appActivity"] = self.app_activity
        caps.update(self.extra)
        return UiAutomator2Options().load_capabilities(caps)


class AppiumDriver:
    """Appium 会话的薄封装。"""

    def __init__(self, server_url: str = "http://127.0.0.1:4723") -> None:
        self.server_url = server_url
        self._driver = None

    def start(self, caps: DeviceCapabilities, retries: int = 2) -> None:
        from appium import webdriver

        last_err = None
        for attempt in range(retries + 1):
            try:
                self._driver = webdriver.Remote(
                    command_executor=self.server_url,
                    options=caps.to_options(),
                )
                return
            except Exception as e:  # 会话创建偶发失败(instrumentation 崩溃等),重试
                last_err = e
                import time as _t
                _t.sleep(3)
        raise RuntimeError(f"Appium 会话创建失败(已重试 {retries} 次): {last_err}")

    @property
    def driver(self):
        if self._driver is None:
            raise RuntimeError("Appium 会话未启动,请先 start()")
        return self._driver

    def screenshot(self, path: str) -> str:
        """截图到本地路径,返回该路径。"""
        self.driver.get_screenshot_as_file(path)
        return path

    def page_source(self) -> str:
        """返回界面元素树(XML)。喂给大模型做精准定位的关键。"""
        return self.driver.page_source

    def current_activity(self) -> str:
        return self.driver.current_activity

    def find_texts(self) -> List[str]:
        """提取当前界面所有可见文本(快速判断"有没有某按钮/文案")。

        用 page_source 单次快照解析,避免在动态界面(如视频播放页)上
        逐元素取属性导致的 StaleElementReferenceException。
        """
        import xml.etree.ElementTree as ET

        texts: List[str] = []
        try:
            root = ET.fromstring(self._page_source_safe())
        except ET.ParseError:
            return texts
        for el in root.iter():
            t = el.attrib.get("text") or el.attrib.get("content-desc")
            if t and t.strip():
                texts.append(t.strip())
        return texts

    def tap_text(self, text: str, exact: bool = False) -> bool:
        """按可见文本点击元素,成功返回 True。"""
        from appium.webdriver.common.appiumby import AppiumBy

        expr = (
            f'new UiSelector().text("{text}")'
            if exact
            else f'new UiSelector().textContains("{text}")'
        )
        try:
            el = self.driver.find_element(AppiumBy.ANDROID_UIAUTOMATOR, expr)
            el.click()
            return True
        except Exception:
            return False

    def window_size(self) -> Tuple[int, int]:
        s = self.driver.get_window_size()
        return s["width"], s["height"]

    def back(self) -> None:
        """按系统返回键。"""
        self.driver.back()

    def swipe_up(self, duration_ms: int = 400) -> None:
        """从屏幕下方向上滑(短剧 app 里用于切到下一集 / 上滑浏览)。"""
        w, h = self.window_size()
        self.driver.swipe(w // 2, int(h * 0.8), w // 2, int(h * 0.2), duration_ms)

    def swipe_down(self, duration_ms: int = 400) -> None:
        """从屏幕上方向下滑(切到上一集 / 下拉)。"""
        w, h = self.window_size()
        self.driver.swipe(w // 2, int(h * 0.2), w // 2, int(h * 0.8), duration_ms)

    # ------------------------------------------------------------------
    # 条件等待(替代 time.sleep 死等)—— 移动端没有干净的 network-idle 信号,
    # 但可以轮询"界面是否已到达期望状态",这比按秒死等更稳、更快。
    # ------------------------------------------------------------------
    def wait_until(self, predicate, timeout_s: float = 10.0, interval_s: float = 0.5) -> bool:
        """轮询 predicate() 直到为真或超时。predicate 无参、返回 bool。

        用法: app.wait_until(lambda: "我的钱包" in app.find_texts())
        :return: 期望在超时内达成返回 True,否则 False(调用方据此断言/兜底)。
        """
        import time as _t

        deadline = _t.time() + timeout_s
        while _t.time() < deadline:
            try:
                if predicate():
                    return True
            except Exception:
                pass  # 界面切换瞬间取属性可能抛异常,吞掉继续轮询
            _t.sleep(interval_s)
        try:
            return bool(predicate())
        except Exception:
            return False

    def wait_for_text(self, text: str, timeout_s: float = 10.0, exact: bool = False) -> bool:
        """等待某文本在界面出现(替代'点完 sleep(3) 再断言')。"""
        def _present() -> bool:
            texts = self.find_texts()
            return (text in texts) if exact else any(text in t for t in texts)

        return self.wait_until(_present, timeout_s=timeout_s)

    def wait_for_activity_change(self, before: str, timeout_s: float = 10.0) -> str:
        """等待 Activity 从 before 变化(替代点击跳转后 sleep 死等)。返回当前 Activity。"""
        self.wait_until(lambda: self.current_activity() != before, timeout_s=timeout_s)
        return self.current_activity()

    def tap_text_and_wait(self, text: str, wait_text: str, exact: bool = False,
                          timeout_s: float = 10.0) -> bool:
        """点击 text,并等待 wait_text 出现,两步都成功才返回 True(点击+条件等待合一)。"""
        if not self.tap_text(text, exact=exact):
            return False
        return self.wait_for_text(wait_text, timeout_s=timeout_s)

    def _page_source_safe(self, retries: int = 2) -> str:
        """获取 page_source,对偶发异常重试。"""
        last = ""
        for _ in range(retries + 1):
            try:
                return self.driver.page_source
            except Exception:
                import time as _t
                _t.sleep(0.5)
                last = ""
        return last

    def clickable_elements(self) -> List[Dict[str, Any]]:
        """返回所有可点击元素的坐标信息,用于分析按钮布局。

        同样基于 page_source 单次快照,避免 stale element 问题。
        每项: {x1,y1,x2,y2,cx,cy,cls,text}
        """
        import re
        import xml.etree.ElementTree as ET

        out: List[Dict[str, Any]] = []
        try:
            root = ET.fromstring(self._page_source_safe())
        except ET.ParseError:
            return out
        for el in root.iter():
            if el.attrib.get("clickable") != "true":
                continue
            nums = re.findall(r"\d+", el.attrib.get("bounds", ""))
            if len(nums) != 4:
                continue
            x1, y1, x2, y2 = map(int, nums)
            out.append({
                "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
                "cls": (el.attrib.get("class", "")).split(".")[-1],
                "text": el.attrib.get("text") or el.attrib.get("content-desc") or "",
            })
        return out

    def text_elements(self) -> List[Dict[str, Any]]:
        """返回所有带文本的节点 + 坐标(用于布局/上下位置判断)。

        关键:很多可点击卡片(订阅/套餐)自身没有 text,文字在子 TextView 里,
        所以判断"谁在上谁在下"必须用文本节点的坐标,而不是 clickable_elements 的 text。
        每项: {x1,y1,x2,y2,cx,cy,cls,text}
        """
        import re
        import xml.etree.ElementTree as ET

        out: List[Dict[str, Any]] = []
        try:
            root = ET.fromstring(self._page_source_safe())
        except ET.ParseError:
            return out
        for el in root.iter():
            text = el.attrib.get("text") or el.attrib.get("content-desc") or ""
            if not text.strip():
                continue
            nums = re.findall(r"\d+", el.attrib.get("bounds", ""))
            if len(nums) != 4:
                continue
            x1, y1, x2, y2 = map(int, nums)
            out.append({
                "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
                "cls": (el.attrib.get("class", "")).split(".")[-1],
                "text": text.strip(),
            })
        return out

    def quit(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            finally:
                self._driver = None
