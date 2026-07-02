"""卡点集付费面板布局校验 —— 真机 Appium 测试。

需求:在首页随便选一部剧 -> 进入剧集页 -> 上滑直到卡点集弹出付费面板 ->
校验面板的订阅商品是不是「上订阅、下内购」布局。

遵循 .kiro/steering/appium-testing.md 与 shortmax-app-testing 技能:
- 复用 conftest 的 `app`(已连接会话)与 `step`(分步日志)夹具;
- no_reset=True,用例开头先导航到已知起点(首页);
- 用 find_texts()/text_elements()/clickable_elements()/page_source() 做运行时动态断言;
- 判断"上订阅下内购"用 text_elements() 的 cy 坐标(订阅/套餐卡片自身 text 为空,
  必须用文本节点坐标,不能用 clickable_elements 的 text)。
"""
from __future__ import annotations

import time

# 剧集/播放页 Activity 标志
THEATER_ACTIVITY = "ReelTheaterActivity"
HOME_ACTIVITY = "ReelHubActivity"

# 订阅类(subscription)特征文本:面板上不一定出现"订阅"二字
SUB_KEYWORDS = ["周卡", "年卡", "月卡", "会员", "自动续费", "续费", "解锁所有", "Pro"]
# 内购类(IAP / 金币解锁)特征文本
IAP_KEYWORDS = ["金币", "奖励币", "应用内购买"]
# 强信号:确实进入了付费面板
PAYWALL_SIGNALS = ["价格", "应用内购买", "自动解锁", "解锁剧集", "解锁本集", "解锁所有"]


def ensure_home_page(app, step=None, retries: int = 6) -> bool:
    """导航回首页(发现页)。以「我的」底部 tab 可见且当前在 ReelHubActivity 为标志。"""
    time.sleep(2)  # 初始等待加载
    for i in range(retries):
        act = app.current_activity() or ""
        texts = app.find_texts()
        # 首页底部 tab 通常含「我的」「奖励」等;且 Activity 为 ReelHubActivity
        if HOME_ACTIVITY in act and ("我的" in texts or "发现" in texts or "短剧" in texts):
            return True
        if step:
            step(f"尚未到首页(第{i+1}次),当前 Activity={act}")
        # 子页面 -> 返回上一层
        app.back()
        time.sleep(1.8)
    act = app.current_activity() or ""
    texts = app.find_texts()
    return HOME_ACTIVITY in act and ("我的" in texts or "发现" in texts or "短剧" in texts)


def enter_first_drama(app, step) -> bool:
    """在首页点击任意一部剧,进入剧集播放页(ReelTheaterActivity)。"""
    w, h = app.window_size()
    before = app.current_activity()

    # 优先点击屏幕中上部、面积较大的可点击卡片(剧封面卡片),避开底部导航与顶部状态栏
    clickables = app.clickable_elements()
    candidates = []
    for e in clickables:
        cx, cy = e["cx"], e["cy"]
        area = (e["x2"] - e["x1"]) * (e["y2"] - e["y1"])
        # 排除底部导航区(y>85%)与极小元素;偏向卡片大小的元素
        if cy > h * 0.85 or cy < h * 0.10:
            continue
        if area < (w * h) * 0.02:  # 太小的(图标/按钮)跳过
            continue
        candidates.append((area, e))

    # 面积从大到小尝试,点击进入播放页
    candidates.sort(key=lambda t: -t[0])
    step(f"首页找到候选剧卡片 {len(candidates)} 个,逐个尝试点击进入剧集页")
    for idx, (_, e) in enumerate(candidates[:6]):
        step(f"  尝试点击候选 {idx+1}: cx={e['cx']} cy={e['cy']} cls={e['cls']} text={e['text']!r}")
        try:
            app.driver.tap([(e["cx"], e["cy"])])
        except Exception as ex:
            step(f"  点击异常: {ex}")
            continue
        time.sleep(3)
        act = app.current_activity() or ""
        if THEATER_ACTIVITY in act:
            step(f"  已进入剧集页: {before} -> {act}")
            return True
        # 没进播放页,可能进了别的子页,返回首页再试下一个候选
        if HOME_ACTIVITY not in act:
            app.back()
            time.sleep(1.5)
        # 若仍在首页,继续尝试下一个候选
        if not ensure_home_page(app):
            ensure_home_page(app, step)
    return THEATER_ACTIVITY in (app.current_activity() or "")


def find_paywall(app, step, max_swipes: int = 12) -> bool:
    """在剧集页上滑切集,直到检测到付费面板特征文本。"""
    for i in range(max_swipes):
        texts = app.find_texts()
        joined = " ".join(texts)
        hit_signal = any(sig in joined for sig in PAYWALL_SIGNALS)
        has_sub = any(any(k in t for k in SUB_KEYWORDS) for t in texts)
        has_iap = any(any(k in t for k in IAP_KEYWORDS) for t in texts)
        # 强信号 + 同时存在订阅/内购线索 -> 认为到了付费面板
        if hit_signal and (has_sub or has_iap):
            step(f"第{i}次检测:命中付费面板特征,文本片段={texts[:20]}")
            return True
        step(f"第{i+1}次上滑切集(尚未出现付费面板)")
        app.swipe_up()
        time.sleep(2.5)
    # 最后再判一次
    texts = app.find_texts()
    joined = " ".join(texts)
    return any(sig in joined for sig in PAYWALL_SIGNALS) and (
        any(any(k in t for k in SUB_KEYWORDS) for t in texts)
        or any(any(k in t for k in IAP_KEYWORDS) for t in texts)
    )


def test_paywall_subscription_above_iap(app, step):
    """卡点集付费面板应为「上订阅、下内购」布局。"""
    step("Step1: 导航到首页(已知起点)")
    assert ensure_home_page(app, step), (
        f"无法导航到首页,当前 Activity={app.current_activity()}"
    )

    step("Step2: 在首页随便选一部剧,进入剧集页")
    assert enter_first_drama(app, step), (
        f"未能进入剧集页(ReelTheaterActivity),当前 Activity={app.current_activity()}"
    )

    step("Step3: 在剧集页上滑切集,寻找卡点集的付费面板")
    assert find_paywall(app, step), (
        f"上滑多次仍未检测到付费面板。当前文本: {app.find_texts()[:30]}"
    )

    step("Step4: 读取付费面板所有文本节点,按坐标分析上下布局")
    els = app.text_elements()
    step(f"付费面板文本节点共 {len(els)} 个")

    # 识别订阅类商品(用文本节点,不用 clickable 的 text)
    subs = [e for e in els if any(k in e["text"] for k in SUB_KEYWORDS)]
    for e in subs:
        step(f"  [订阅] cy={e['cy']} text={e['text']!r}")
    assert subs, (
        f"未识别到订阅类商品(关键词 {SUB_KEYWORDS})。"
        f"面板文本: {[e['text'] for e in els][:30]}"
    )

    sub_top = min(e["cy"] for e in subs)

    # 内购商品应在订阅区之下:用 cy>=订阅最上沿 过滤,排除顶部"价格:/余额:"头部
    iaps = [
        e for e in els
        if any(k in e["text"] for k in IAP_KEYWORDS) and e["cy"] >= sub_top
    ]
    for e in iaps:
        step(f"  [内购] cy={e['cy']} text={e['text']!r}")
    assert iaps, (
        f"未识别到位于订阅区之下的内购类商品(关键词 {IAP_KEYWORDS},cy>={sub_top})。"
        f"面板文本: {[(e['cy'], e['text']) for e in els][:30]}"
    )

    sub_cy = sum(e["cy"] for e in subs) / len(subs)
    iap_cy = sum(e["cy"] for e in iaps) / len(iaps)
    step(f"Step5: 订阅区平均 cy={sub_cy:.0f},内购区平均 cy={iap_cy:.0f}(cy 越小越靠上)")

    assert sub_cy < iap_cy, (
        f"布局不符合「上订阅下内购」:订阅平均 cy={sub_cy:.0f} 应小于内购平均 cy={iap_cy:.0f}。"
        f"订阅项={[(e['cy'], e['text']) for e in subs]} 内购项={[(e['cy'], e['text']) for e in iaps]}"
    )
    step("✅ 符合预期:付费面板为「上订阅、下内购」布局")

    # 收尾:退出付费面板,避免影响后续用例
    app.back()
    time.sleep(1)
