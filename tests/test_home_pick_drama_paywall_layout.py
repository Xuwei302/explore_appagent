"""首页随机选剧 -> 进剧集页 -> 滑到卡点集 -> 校验付费面板「上订阅、下内购」。

需求:测试随便在首页选择一部剧,进入到剧集页面,向上滑动到「卡点集」(触发付费
的那一集)。当订阅/付费面板弹出时,校验面板里的商品布局是否为「上订阅、下内购」
(订阅类商品在上方,金币内购类商品在下方)。

风格遵循 tests/test_recharge_page.py / tests/test_episode_paywall_panel.py 与
.kiro/steering/appium-testing.md:
- 复用 conftest 的 `app` 夹具拿到已连接会话;`step` 夹具记录分步日志(进报告/控制台)。
- 因 no_reset=True,用例开头先导航到已知起点(首页/发现 tab)。
- 用 find_texts()/clickable_elements()/page_source() 做断言,不写死结论。
- 截图由 conftest 的 pytest-html 钩子自动内嵌;关键步骤额外存 artifacts/。

AppiumDriver 未封装滑动/点坐标,这里用 UiAutomator2 原生手势 + W3C 指针动作兜底实现,
仅写入 tests/、artifacts/,不改测试目录以外的文件。
"""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

ARTIFACTS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "artifacts")

# 首页短剧卡片名称的 resource-id 结尾(沿用 test_home_duplicate_titles 的探查结果)
TITLE_RID_SUFFIX = "shorts_name_tv"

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
# 卡点集/付费墙的强信号
PAYWALL_HINTS = [
    "解锁", "开通", "订阅", "会员", "VIP", "vip", "立即", "充值", "金币",
]


def _shot(app, name: str) -> str:
    os.makedirs(ARTIFACTS, exist_ok=True)
    path = os.path.join(ARTIFACTS, name)
    try:
        app.screenshot(path)
    except Exception:
        pass
    return path


# ----------------------------- 起点导航 -----------------------------
def ensure_home_page(app, step=None, retries: int = 5) -> bool:
    """导航到「首页/发现」tab(以出现短剧卡片为标志),与初始状态无关。"""
    time.sleep(2)  # 初始等待页面加载,避免误判
    for i in range(retries):
        if _drama_cards_on_screen(app):
            return True
        texts = app.find_texts()
        if step:
            step(f"尚未到首页(第{i+1}次),当前 Activity={app.current_activity()}")
        # 底部存在「发现」tab 时点击进入首页
        if "发现" in texts and app.tap_text("发现", exact=True):
            time.sleep(2.5)
            if _drama_cards_on_screen(app):
                return True
        else:
            # 可能停留在子页面/弹窗,返回上一层再试
            app.back()
            time.sleep(1.5)
    return bool(_drama_cards_on_screen(app))


def _drama_cards_on_screen(app) -> List[Dict]:
    """解析当前 page_source,返回本屏可见的短剧卡片(名称 + 坐标)。

    每项: {text, x1,y1,x2,y2, cx,cy}
    """
    try:
        xml = app.page_source()
    except Exception:
        return []
    out: List[Dict] = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for node in root.iter():
        rid = node.attrib.get("resource-id", "")
        txt = (node.attrib.get("text") or "").strip()
        if not (rid.endswith(TITLE_RID_SUFFIX) and txt):
            continue
        nums = re.findall(r"\d+", node.attrib.get("bounds", ""))
        if len(nums) != 4:
            continue
        x1, y1, x2, y2 = map(int, nums)
        out.append({
            "text": txt,
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
        })
    return out


# ----------------------------- 手势实现 -----------------------------
def _tap_xy(app, x: int, y: int) -> None:
    """点击屏幕坐标:优先 UiAutomator2 原生手势,失败退回 W3C 指针动作。"""
    try:
        app.driver.execute_script("mobile: clickGesture", {"x": int(x), "y": int(y)})
        return
    except Exception:
        pass
    from selenium.webdriver.common.actions import interaction
    from selenium.webdriver.common.actions.action_builder import ActionBuilder
    from selenium.webdriver.common.actions.pointer_input import PointerInput

    finger = PointerInput(interaction.POINTER_TOUCH, "finger")
    actions = ActionBuilder(app.driver, mouse=finger)
    actions.pointer_action.move_to_location(int(x), int(y))
    actions.pointer_action.pointer_down()
    actions.pointer_action.pause(0.1)
    actions.pointer_action.pointer_up()
    actions.perform()


def swipe_up(app, duration_ms: int = 500) -> None:
    """在屏幕中部由下往上滑(切到下一集/下一屏)。"""
    w, h = app.window_size()
    x = w // 2
    _w3c_swipe(app, x, int(h * 0.80), x, int(h * 0.20), duration_ms)


def _w3c_swipe(app, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500) -> None:
    """优先 UiAutomator2 swipeGesture,失败退回 W3C 指针动作。"""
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


# ----------------------------- 选剧 -----------------------------
def pick_a_drama(app, step=None) -> Optional[str]:
    """在首页随便选一部剧并点进去,返回所选剧名;失败返回 None。"""
    cards = _drama_cards_on_screen(app)
    if not cards:
        return None
    # 选一张「在可视区域、坐标稳妥」的卡(取中间偏上的一张,避开顶部状态栏/底部 tab)
    w, h = app.window_size()
    visible = [c for c in cards if h * 0.12 < c["cy"] < h * 0.85]
    target = visible[0] if visible else cards[0]
    name = target["text"]
    before = app.current_activity()
    if step:
        step(f"随机选中短剧「{name}」(cx={target['cx']}, cy={target['cy']}),点击进入")
    # 先按文本点,点不到再按坐标点
    if not app.tap_text(name, exact=True):
        _tap_xy(app, target["cx"], target["cy"])
    time.sleep(3)
    after = app.current_activity()
    if step:
        step(f"页面跳转: {before} -> {after}")
    return name


# ----------------------------- 面板解析 -----------------------------
def text_elements(app) -> List[Dict]:
    """解析 page_source,返回带坐标的文本元素列表(用于判断上/下排布)。"""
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
        nums = re.findall(r"\d+", node.attrib.get("bounds", ""))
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
    """把元素分到「订阅类」与「内购类」两组。同含两类关键词时优先归订阅类。"""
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
    hint_hits = sum(1 for k in PAYWALL_HINTS if k in blob)
    return hint_hits >= 2 and (has_sub or has_iap)


# ----------------------------- 用例 -----------------------------
def test_home_pick_drama_paywall_layout(app, step):
    """首页随便选一部剧 -> 进剧集页 -> 滑到卡点集 -> 校验「上订阅、下内购」。"""
    step("导航到首页(发现 tab,已知起点)")
    assert ensure_home_page(app, step), "无法导航到首页(发现 tab),或首页未出现短剧卡片"
    _shot(app, "pick_drama_01_home.png")

    step("在首页随便选一部剧并进入剧集页")
    picked = pick_a_drama(app, step)
    assert picked, "首页未能选中任何短剧卡片(未找到 shorts_name_tv)"
    time.sleep(2)
    _shot(app, "pick_drama_02_episode.png")
    step(f"已进入剧集页,所选短剧=「{picked}」,当前 Activity={app.current_activity()}")

    step("向上滑动逐集查找「卡点集」付费面板")
    max_swipes = 12
    found = is_paywall_present(app)
    for i in range(max_swipes):
        if found:
            break
        step(f"第 {i+1}/{max_swipes} 次上滑切换剧集,寻找卡点集付费面板")
        swipe_up(app)
        time.sleep(2.5)
        sample = app.find_texts()[:8]
        step(f"  当前 Activity={app.current_activity()};界面文本样例={sample}")
        found = is_paywall_present(app)

    _shot(app, "pick_drama_03_paywall.png")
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

    step("比较两组纵向位置:订阅应在上(cy 更小),内购应在下(cy 更大)")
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
