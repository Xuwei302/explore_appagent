"""付费面板布局用例 —— 随便选一部剧进剧集页,滑到卡点集,校验付费面板「上订阅下内购」。

需求:
- 在首页随便选择一部短剧,进入剧集(播放)页;
- 上滑切集,直到出现「卡点集」(锁定集)的付费面板;
- 校验该面板的订阅商品在上、单集内购(金币解锁)在下,即「上订阅下内购」。

风格遵循 .kiro/steering/appium-testing.md 与 tests/test_recharge_page.py:
- 用 `app` 夹具拿到已连接会话,`step` 夹具记录分步日志;
- 因 no_reset=True,用例开头先导航到已知起点(首页);
- 用 find_texts()/clickable_elements()/page_source() 做运行时动态断言,不硬编码坐标。
"""
from __future__ import annotations

import time

# 剧集/播放页 Activity(见 SKILL.md 页面地图)
THEATER_ACTIVITY_KEYWORD = "ReelTheaterActivity"
REELHUB_ACTIVITY_KEYWORD = "ReelHubActivity"

# 付费面板的两类商品特征文本(见 SKILL.md「上订阅下内购」)
SUBSCRIPTION_KEYWORDS = ["订阅", "周卡", "年卡", "月卡", "会员", "自动续费", "解锁所有", "畅看全部"]
IAP_KEYWORDS = ["金币", "解锁本集", "解锁此集", "解锁本剧", "余额", "金币解锁", "单集"]

MAX_SWIPES = 12  # 最多上滑次数,避免死循环


def ensure_home_page(app, step=None, retries: int = 6) -> bool:
    """导航回首页(以底部导航 tab「我的」「发现」等存在为标志),与初始状态无关。"""
    time.sleep(2)  # 初始等待页面加载
    for i in range(retries):
        act = app.current_activity() or ""
        texts = app.find_texts()
        # 首页/账号页都在 ReelHubActivity,底部有「我的」「发现」等 tab
        if REELHUB_ACTIVITY_KEYWORD in act and ("我的" in texts or "发现" in texts):
            return True
        if step:
            step(f"尚未到首页(第{i+1}次),当前 Activity={act}")
        # 优先点底部「发现」tab 回到首页内容流
        if app.tap_text("发现", exact=True):
            time.sleep(2)
        else:
            # 不在 ReelHub(可能在子页面/播放页),返回上一层再试
            app.back()
            time.sleep(1.5)
    act = app.current_activity() or ""
    texts = app.find_texts()
    return REELHUB_ACTIVITY_KEYWORD in act and ("我的" in texts or "发现" in texts)


def enter_any_drama(app, step) -> bool:
    """在首页随便点一部剧,进入剧集(播放)页。成功返回 True。"""
    before = app.current_activity()
    w, h = app.window_size()

    # 优先:点页面中部偏上的可点击元素(短剧封面卡片通常占据内容区主体)
    clickables = app.clickable_elements()
    step(f"首页可点击元素共 {len(clickables)} 个,尝试挑选一张短剧卡片")

    # 过滤掉顶部状态栏 / 底部导航栏区域,保留内容区(0.12h ~ 0.82h)的卡片
    candidates = [
        e for e in clickables
        if 0.12 * h < e["cy"] < 0.82 * h
        and (e["x2"] - e["x1"]) > w * 0.18  # 有一定宽度,像卡片
    ]
    # 面积大的更可能是封面卡片,优先点
    candidates.sort(key=lambda e: (e["x2"] - e["x1"]) * (e["y2"] - e["y1"]), reverse=True)
    step(f"内容区候选卡片 {len(candidates)} 个")

    for idx, e in enumerate(candidates[:5]):
        step(f"尝试点击候选卡片#{idx+1}: 中心=({e['cx']},{e['cy']}) cls={e['cls']} text={e['text']!r}")
        try:
            app.driver.tap([(e["cx"], e["cy"])])
        except Exception as ex:
            step(f"  点击异常:{ex}")
            continue
        time.sleep(3)
        act = app.current_activity() or ""
        if THEATER_ACTIVITY_KEYWORD in act:
            step(f"已进入剧集页:{before} -> {act}")
            return True
        if act != (before or ""):
            step(f"页面跳转到 {act}(非剧集页),返回首页重试")
            app.back()
            time.sleep(1.5)
            ensure_home_page(app, step)

    step("逐个卡片点击未进入剧集页,兜底:点屏幕内容区中心")
    try:
        app.driver.tap([(w // 2, int(h * 0.4))])
        time.sleep(3)
    except Exception:
        pass
    act = app.current_activity() or ""
    return THEATER_ACTIVITY_KEYWORD in act


def _is_paywall(texts) -> bool:
    """判断当前界面是否为卡点集付费面板:同时含订阅类与内购类特征文本。"""
    has_sub = any(any(k in t for t in texts) for k in SUBSCRIPTION_KEYWORDS)
    has_iap = any(any(k in t for t in texts) for k in IAP_KEYWORDS)
    return has_sub and has_iap


def _match_elements(clickables, keywords):
    """返回 text 命中任一 keyword 的可点击元素。"""
    hit = []
    for e in clickables:
        t = e.get("text") or ""
        if any(k in t for k in keywords):
            hit.append(e)
    return hit


def test_paywall_subscription_above_iap(app, step):
    """随便选一部剧 -> 进剧集页 -> 滑到卡点集 -> 校验付费面板「上订阅下内购」。"""
    step("导航到首页(已知起点)")
    assert ensure_home_page(app, step), (
        f"无法导航到首页,当前 Activity={app.current_activity()},文本={app.find_texts()[:30]}"
    )

    step("在首页随便选择一部短剧,进入剧集页")
    assert enter_any_drama(app, step), (
        f"未能从首页进入剧集页(ReelTheaterActivity),当前 Activity={app.current_activity()}"
    )

    step("在剧集页上滑切集,寻找卡点集的付费面板")
    paywall_found = False
    for i in range(MAX_SWIPES):
        texts = app.find_texts()
        if _is_paywall(texts):
            step(f"第 {i} 次上滑后检测到付费面板特征(订阅+内购同时出现)")
            paywall_found = True
            break
        step(f"第 {i+1} 次上滑切集(当前未见付费面板)")
        app.swipe_up()
        time.sleep(2.5)
    else:
        # 循环正常结束前再检测一次最后一屏
        if _is_paywall(app.find_texts()):
            paywall_found = True

    assert paywall_found, (
        f"上滑 {MAX_SWIPES} 次仍未出现卡点集付费面板。"
        f"当前界面文本: {app.find_texts()[:30]}"
    )

    step("付费面板已出现,扫描可点击元素,区分订阅类与内购类商品")
    clickables = app.clickable_elements()
    step(f"面板可点击元素共 {len(clickables)} 个")

    sub_els = _match_elements(clickables, SUBSCRIPTION_KEYWORDS)
    iap_els = _match_elements(clickables, IAP_KEYWORDS)

    for e in sub_els:
        step(f"  订阅类元素: cy={e['cy']} text={e['text']!r}")
    for e in iap_els:
        step(f"  内购类元素: cy={e['cy']} text={e['text']!r}")

    # 若可点击元素未带文本(图标按钮),用全部文本节点的整体位置兜底说明
    assert sub_els, (
        f"付费面板未定位到订阅类可点击商品。面板文本: {app.find_texts()[:30]};"
        f"可点击文本: {[e['text'] for e in clickables]}"
    )
    assert iap_els, (
        f"付费面板未定位到内购(金币解锁)类可点击商品。面板文本: {app.find_texts()[:30]};"
        f"可点击文本: {[e['text'] for e in clickables]}"
    )

    # 校验「上订阅下内购」:订阅类纵向中心(cy)应整体小于内购类(更靠上)
    sub_top = min(e["cy"] for e in sub_els)      # 订阅类最靠上的位置
    sub_bottom = max(e["cy"] for e in sub_els)   # 订阅类最靠下的位置
    iap_top = min(e["cy"] for e in iap_els)      # 内购类最靠上的位置
    step(f"订阅类 cy 范围=[{sub_top},{sub_bottom}],内购类最靠上 cy={iap_top}")

    assert sub_bottom < iap_top, (
        f"付费面板布局不符合「上订阅下内购」:订阅类最下 cy={sub_bottom} "
        f"未完全在内购类最上 cy={iap_top} 之上。"
        f"订阅元素文本={[e['text'] for e in sub_els]},内购元素文本={[e['text'] for e in iap_els]}"
    )
    step("✅ 符合预期:付费面板为「上订阅下内购」布局(订阅在上,金币内购在下)")

    app.back()
    time.sleep(1)
