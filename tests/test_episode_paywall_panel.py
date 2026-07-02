"""剧集页卡点集订阅面板用例 —— 真机 Appium 测试(含真实滑动 + 分步日志)。

需求:在剧集(短剧)播放页向上滑动到「卡点集」(触发付费的那一集),
当订阅/付费面板弹出时,校验面板里的商品布局是否为「上订阅、下内购」
(即:订阅类商品在上方,金币内购类商品在下方)。

风格遵循 tests/test_recharge_page.py 与 .kiro/steering/appium-testing.md:
- 用 `app` 夹具拿到已连接会话;`step` 夹具记录分步日志(进报告/控制台)。
- 因 no_reset=True,先把 app 导航回已知起点(剧集播放页)。
- 截图由 conftest 的 pytest-html 钩子自动内嵌,无需手动截图。
- 用 find_texts()/clickable_elements()/page_source() 做断言,不写死结论。

说明:AppiumDriver 没有封装滑动,这里用 W3C 标准指针动作在 app.driver 上实现
(仅写入 tests/,不改测试目录以外的文件)。
"""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from typing import Dict, List, Tuple

# ----------------------------- 关键词词典 -----------------------------
# 订阅类(连续包月/会员/周月年卡 等)
SUB_KEYWORDS = [
    "订阅", "续费", "续订", "连续", "包月", "包周", "包年", "包季",
    "会员", "VIP", "vip", "周卡", "月卡", "年卡", "季卡",
    "/周", "/月", "/年", "每周", "每月", "每年", "Subscribe", "subscription",
]
# 内购类(金币充值 等一次性购买)
IAP_KEYWORDS = [
    "金币", "充值", "奖励币", "coins", "coin", "Coins", "Coin",
]
# 卡点集/付费墙的强信号(用于判断是否已经滑到付费集)
PAYWALL_HINTS = [
    "解锁", "开通", "订阅", "会员", "VIP", "vip", "立即", "充值", "金币",
]


# ----------------------------- 起点导航 -----------------------------
def ensure_player_start(app, step=None, retries: int = 6) -> bool:
    """把 app 导航回剧集播放页这一类「已知起点」。

    策略:确保停留在被测 app 的主播放界面(ReelHub 系列 Activity),
    若当前在子页面/弹窗,则逐层返回。返回 True 表示已处于 app 内主界面。
    """
    time.sleep(2)  # 初始等待页面加载,避免误判
    for i in range(retries):
        act = app.current_activity() or ""
        if step:
            step(f"定位起点(第{i+1}次),当前 Activity={act}")
        # ReelHubActivity / 播放类 Activity 视为主界面起点
        if any(k in act for k in ("ReelHub", "Main", "Home", "Reel", "Player", "Video")):
            return True
        # 否则返回上一层再试(关闭可能存在的弹窗/子页)
        app.back()
        time.sleep(1.5)
    # 兜底:只要还在被测 app 内就认为可用
    return bool(app.current_activity())


# ----------------------------- 滑动实现 -----------------------------
def swipe_up(app, duration_ms: int = 500) -> None:
    """在屏幕中部由下往上滑(切到下一集),用 W3C 标准指针动作实现。"""
    w, h = app.window_size()
    x = w // 2
    y_start = int(h * 0.80)
    y_end = int(h * 0.20)
    _w3c_swipe(app, x, y_start, x, y_end, duration_ms)


def _w3c_swipe(app, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> None:
    """优先用 UiAutomator2 的 mobile: swipeGesture,失败再退回 W3C 指针动作。"""
    # 方式一:UiAutomator2 原生手势(最稳)
    try:
        w, h = app.window_size()
        app.driver.execute_script(
            "mobile: swipeGesture",
            {
                "left": int(w * 0.1),
                "top": int(h * 0.2),
                "width": int(w * 0.8),
                "height": int(h * 0.6),
                "direction": "up",
                "percent": 0.85,
                "speed": 1500,
            },
        )
        return
    except Exception:
        pass
    # 方式二:W3C 标准指针动作(通用兜底)
    from selenium.webdriver.common.actions import interaction
    from selenium.webdriver.common.actions.action_builder import ActionBuilder
    from selenium.webdriver.common.actions.pointer_input import PointerInput

    finger = PointerInput(interaction.POINTER_TOUCH, "finger")
    actions = ActionBuilder(app.driver, mouse=finger)
    actions.pointer_action.move_to_location(x1, y1)
    actions.pointer_action.pointer_down()
    actions.pointer_action.pause(duration_ms / 1000.0)
    actions.pointer_action.move_to_location(x2, y2)
    actions.pointer_action.pointer_up()
    actions.perform()


# ----------------------------- 界面解析 -----------------------------
def text_elements(app) -> List[Dict]:
    """解析 page_source,返回带坐标的文本元素列表。

    每项: {text, x1,y1,x2,y2, cy}
    比 find_texts() 多了坐标,便于判断「上/下」排布。
    """
    xml = app.page_source()
    out: List[Dict] = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for node in root.iter():
        text = (node.attrib.get("text") or node.attrib.get("content-desc") or "").strip()
        if not text:
            continue
        bounds = node.attrib.get("bounds", "")
        nums = re.findall(r"\d+", bounds)
        if len(nums) != 4:
            continue
        x1, y1, x2, y2 = map(int, nums)
        out.append({
            "text": text,
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "cy": (y1 + y2) // 2,
        })
    return out


def _match(text: str, keywords: List[str]) -> bool:
    return any(k in text for k in keywords)


def classify_panel(elements: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """把元素分到「订阅类」与「内购类」两组(按关键词)。

    注意:同一条文本可能同时含两类关键词,优先归到订阅类(订阅信号更强)。
    """
    subs, iaps = [], []
    for e in elements:
        if _match(e["text"], SUB_KEYWORDS):
            subs.append(e)
        elif _match(e["text"], IAP_KEYWORDS):
            iaps.append(e)
    return subs, iaps


def is_paywall_present(app) -> bool:
    """当前界面是否出现卡点集/付费面板(订阅 + 内购信号同时存在,或强付费提示)。"""
    texts = app.find_texts()
    blob = " ".join(texts)
    has_sub = any(k in blob for k in SUB_KEYWORDS)
    has_iap = any(k in blob for k in IAP_KEYWORDS)
    if has_sub and has_iap:
        return True
    # 兜底:出现明确的解锁/开通付费提示也算
    hint_hits = sum(1 for k in PAYWALL_HINTS if k in blob)
    return hint_hits >= 2 and (has_sub or has_iap)


def _save_shot(app, name: str) -> str:
    os.makedirs("artifacts", exist_ok=True)
    path = os.path.join("artifacts", name)
    try:
        app.screenshot(path)
    except Exception:
        pass
    return path


# ----------------------------- 用例 -----------------------------
def test_swipe_to_paywall_and_check_layout(app, step):
    """滑动到卡点集,校验付费面板为「上订阅、下内购」。"""
    step("导航到剧集播放页(已知起点)")
    assert ensure_player_start(app, step), "无法定位到 app 主播放界面"

    step("如果起点已是付费面板,先记录;否则向上滑动逐集查找卡点集")
    max_swipes = 12
    found = is_paywall_present(app)
    for i in range(max_swipes):
        if found:
            break
        step(f"第 {i+1}/{max_swipes} 次上滑切换剧集,寻找卡点集付费面板")
        swipe_up(app)
        time.sleep(2.5)
        act = app.current_activity()
        sample = app.find_texts()[:8]
        step(f"  当前 Activity={act};界面文本样例={sample}")
        found = is_paywall_present(app)

    _save_shot(app, "episode_paywall_panel.png")
    assert found, (
        f"上滑 {max_swipes} 次仍未出现卡点集付费面板(订阅+内购信号)。"
        f"最后界面文本: {app.find_texts()[:30]}"
    )
    step("✅ 已滑到卡点集,付费面板出现")

    step("解析面板元素,按关键词分「订阅类 / 内购类」两组")
    elements = text_elements(app)
    subs, iaps = classify_panel(elements)
    step(f"订阅类元素 {len(subs)} 个,内购类元素 {len(iaps)} 个")
    for e in subs:
        step(f"  [订阅] cy={e['cy']} text={e['text']!r}")
    for e in iaps:
        step(f"  [内购] cy={e['cy']} text={e['text']!r}")

    assert subs, f"面板中未识别到订阅类商品,界面文本: {app.find_texts()[:30]}"
    assert iaps, f"面板中未识别到内购(金币)类商品,界面文本: {app.find_texts()[:30]}"

    step("比较两组的纵向位置:订阅应在上(cy 更小),内购应在下(cy 更大)")
    sub_center = sum(e["cy"] for e in subs) / len(subs)
    iap_center = sum(e["cy"] for e in iaps) / len(iaps)
    sub_bottom = max(e["y2"] for e in subs)
    iap_top = min(e["y1"] for e in iaps)
    step(f"订阅组中心 cy≈{sub_center:.0f}(底部 y={sub_bottom});"
         f"内购组中心 cy≈{iap_center:.0f}(顶部 y={iap_top})")

    is_sub_on_top = sub_center < iap_center
    step(f"结论:订阅在上、内购在下 = {is_sub_on_top}")

    assert is_sub_on_top, (
        "面板布局不符合「上订阅下内购」:订阅组中心 "
        f"cy≈{sub_center:.0f} 未高于内购组中心 cy≈{iap_center:.0f}。"
        f"订阅元素={[(e['text'], e['cy']) for e in subs]};"
        f"内购元素={[(e['text'], e['cy']) for e in iaps]}"
    )
    step("✅ 符合预期:面板为「上订阅、下内购」布局")

    app.back()
    time.sleep(1)
