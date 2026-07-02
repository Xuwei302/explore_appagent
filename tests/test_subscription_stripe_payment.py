"""卡点集付费(Stripe 支付)端到端用例 + 数据库校验。

需求覆盖:
  1) 在首页随便选一部剧,进入剧集(播放)页;
  2) 在剧集页上滑直到出现「卡点集」付费面板;
  3) 选择底部金色按钮(主付费 CTA);
  4) 选择信用卡 / Stripe 并用测试卡完成支付;
  5) 支付完成后校验 hi_subscription_user 表:pay_amount、dollar、status=1。

风格遵循 .kiro/steering/appium-testing.md 与 tests/test_recharge_page.py:
- 复用 conftest 的 `app`/`step`/`payment`/`db` 夹具(不自己建连接);
- no_reset=True,用例开头先导航到已知起点;
- 用 find_texts()/clickable_elements()/text_elements()/page_source() 做运行时动态断言,
  不硬编码坐标 / 元素 id(坐标仅在运行时从界面快照实时计算);
- 数据库做只读校验。

说明:真机真实支付存在不确定性(网络 / Stripe 环境 / 面板文案变化),断言如实反映界面与库内结果,
不把结论写死。两个测试函数:UI 流程 + DB 校验(库未配置时 DB 用例干净跳过)。
"""
from __future__ import annotations

import os
import time

import pytest

ARTIFACTS = "artifacts"

# 付费面板「卡点集」强信号(同屏出现其一基本可判定到了付费面板)
PAYWALL_STRONG = ["价格:", "价格：", "应用内购买", "自动解锁剧集", "解锁本集", "解锁所有"]
# 付费面板订阅类关键词
SUB_KW = ["周卡", "年卡", "月卡", "会员", "自动续费", "续费", "解锁所有"]
# 付费面板内购类关键词
IAP_KW = ["金币", "奖励币", "应用内购买"]
# 主付费 CTA(底部金色按钮)可能的文字
CTA_KW = ["支付", "立即", "继续", "确认", "解锁", "订阅", "开通", "购买", "去支付", "pay", "continue", "subscribe"]
# 信用卡 / 三方支付入口
CARD_ENTRY_KW = ["信用卡", "银行卡", "卡支付", "credit", "card", "stripe", "debit"]
# 支付成功信号
SUCCESS_KW = ["支付成功", "购买成功", "解锁成功", "开通成功", "成功", "success", "已解锁", "已开通"]

# DB 校验:存放订阅记录的表 + 可能的排序列(取最新一条)
SUB_TABLE = "hi_subscription_user"
ORDER_COLS = ["id", "create_time", "created_at", "ctime", "update_time", "updated_at",
              "add_time", "gmt_create", "pay_time", "create_at"]


# --------------------------------------------------------------------------- #
# 导航 / UI 辅助
# --------------------------------------------------------------------------- #
def _save_shot(app, name: str) -> None:
    """断言关键节点前后存证截图到 artifacts/(失败也好排查)。"""
    try:
        os.makedirs(ARTIFACTS, exist_ok=True)
        app.screenshot(os.path.join(ARTIFACTS, name))
    except Exception:
        pass


def ensure_home_page(app, step, retries: int = 6) -> bool:
    """导航回首页(发现)。标志:在 ReelHubActivity 且底部 tab(发现/短剧)可见、且不在账号页。"""
    time.sleep(2)
    for i in range(retries):
        act = app.current_activity() or ""
        texts = app.find_texts()
        if "ReelHubActivity" in act and ("发现" in texts or "短剧" in texts) and "我的钱包" not in texts:
            return True
        step(f"尚未到首页(第{i+1}次),当前 Activity={act}")
        # 优先点底部「发现」tab 回到首页信息流
        if app.tap_text("发现", exact=True):
            time.sleep(2)
            continue
        if app.tap_text("短剧", exact=True):
            time.sleep(2)
            continue
        # 不在主框架,返回上一层再试
        app.back()
        time.sleep(1.5)
    return "ReelHubActivity" in (app.current_activity() or "")


def _enter_drama(app, step, attempts: int = 6) -> bool:
    """在首页点一张剧卡片,进入剧集播放页(ReelTheaterActivity)。"""
    w, h = app.window_size()
    # 候选:中间内容区、面积较大的可点击卡片(排除顶部栏与底部导航)
    clk = app.clickable_elements()
    cards = [
        e for e in clk
        if h * 0.10 < e["cy"] < h * 0.82
        and (e["x2"] - e["x1"]) > w * 0.18
        and (e["y2"] - e["y1"]) > h * 0.06
    ]
    cards.sort(key=lambda e: (e["x2"] - e["x1"]) * (e["y2"] - e["y1"]), reverse=True)
    step(f"首页找到候选剧卡片 {len(cards)} 张(按面积排序尝试点击)")

    for c in cards[:attempts]:
        step(f"  点击卡片 cx={c['cx']} cy={c['cy']} cls={c['cls']} text={c['text']!r}")
        try:
            app.driver.tap([(c["cx"], c["cy"])])
        except Exception as e:
            step(f"  点击失败: {e}")
            continue
        time.sleep(3)
        act = app.current_activity() or ""
        if "ReelTheaterActivity" in act:
            step(f"  已进入剧集页: {act}")
            return True
        # 误入其它页则回首页再试下一张
        if "ReelHubActivity" not in act:
            app.back()
            time.sleep(1.5)
        ensure_home_page(app, step, retries=3)
    return "ReelTheaterActivity" in (app.current_activity() or "")


def _is_paywall(texts) -> bool:
    joined = " ".join(texts)
    if any(s in joined for s in PAYWALL_STRONG):
        return True
    # 次强信号:同屏既有订阅类又有内购/解锁类
    has_sub = any(k in joined for k in SUB_KW)
    has_iap = any(k in joined for k in IAP_KW) or "解锁" in joined
    return has_sub and has_iap


def _find_paywall(app, step, max_swipes: int = 15) -> bool:
    """在剧集页持续上滑,直到出现卡点集付费面板。设上限,找不到干净失败。"""
    for i in range(max_swipes):
        texts = app.find_texts()
        if _is_paywall(texts):
            step(f"第 {i} 次检测命中付费面板,界面文本片段: {texts[:25]}")
            return True
        step(f"第 {i+1} 次上滑找卡点集(当前文本片段: {texts[:12]})")
        app.swipe_up()
        time.sleep(2.5)
    return _is_paywall(app.find_texts())


def _verify_panel_layout(app, step) -> None:
    """按 skill 经验用 text_elements 坐标校验「上订阅下内购」,作为面板正确性的辅助断言。"""
    els = app.text_elements()
    subs = [e for e in els if any(k in e["text"] for k in SUB_KW)]
    if not subs:
        step("未识别到订阅类商品文本(可能为纯单集内购面板),跳过上下布局校验")
        return
    sub_top = min(e["cy"] for e in subs)
    iaps = [e for e in els if any(k in e["text"] for k in IAP_KW) and e["cy"] >= sub_top]
    if not iaps:
        step("未识别到订阅区之下的内购商品,跳过上下布局校验")
        return
    sub_cy = sum(e["cy"] for e in subs) / len(subs)
    iap_cy = sum(e["cy"] for e in iaps) / len(iaps)
    step(f"面板布局:订阅区均值 cy={sub_cy:.0f},内购区均值 cy={iap_cy:.0f}")
    assert sub_cy < iap_cy, "付费面板应为『上订阅下内购』,实际订阅区不在内购区之上"


def _tap_bottom_gold_button(app, step) -> bool:
    """选择底部金色按钮(主付费 CTA)。

    page_source 无颜色信息,故用启发式定位底部金色 CTA:
    1) 先按 CTA 关键词匹配底部可点击按钮(最贴近"金色主按钮");
    2) 退而求其次:取底部区域最宽(通常为通栏金色按钮)的可点击元素。
    """
    w, h = app.window_size()
    clk = app.clickable_elements()
    bottom = [e for e in clk if e["cy"] > h * 0.55]
    step(f"底部区域(y>{int(h*0.55)})可点击元素 {len(bottom)} 个")

    # 1) 关键词命中(可点击元素自身或其文本)
    for e in bottom:
        t = (e["text"] or "").lower()
        if t and any(k.lower() in t for k in CTA_KW):
            step(f"按关键词命中底部 CTA: text={e['text']!r} 坐标=({e['cx']},{e['cy']})")
            try:
                app.driver.tap([(e["cx"], e["cy"])])
                return True
            except Exception as ex:
                step(f"点击失败: {ex}")

    # 2) 文本节点关键词 + 最近的底部可点击容器(卡片文字常在子 TextView)
    txt_els = [e for e in app.text_elements() if e["cy"] > h * 0.55]
    cta_txt = [e for e in txt_els if any(k.lower() in (e["text"] or "").lower() for k in CTA_KW)]
    if cta_txt and bottom:
        target = cta_txt[-1]  # 取最下方的 CTA 文字
        # 找包含该文字中心、面积最小的可点击容器
        containers = [
            e for e in bottom
            if e["x1"] <= target["cx"] <= e["x2"] and e["y1"] <= target["cy"] <= e["y2"]
        ]
        if containers:
            containers.sort(key=lambda e: (e["x2"] - e["x1"]) * (e["y2"] - e["y1"]))
            c = containers[0]
            step(f"按文本节点定位底部 CTA: text={target['text']!r} -> 容器中心=({c['cx']},{c['cy']})")
            try:
                app.driver.tap([(c["cx"], c["cy"])])
                return True
            except Exception as ex:
                step(f"点击失败: {ex}")
        # 没有容器就直接点文字坐标
        step(f"直接点击底部 CTA 文字坐标: ({target['cx']},{target['cy']})")
        try:
            app.driver.tap([(target["cx"], target["cy"])])
            return True
        except Exception as ex:
            step(f"点击失败: {ex}")

    # 3) 兜底:底部最宽的可点击元素(通栏金色按钮通常最宽)
    if bottom:
        bottom.sort(key=lambda e: (e["x2"] - e["x1"]), reverse=True)
        c = bottom[0]
        step(f"兜底点击底部最宽可点击元素: 坐标=({c['cx']},{c['cy']}) cls={c['cls']}")
        try:
            app.driver.tap([(c["cx"], c["cy"])])
            return True
        except Exception as ex:
            step(f"点击失败: {ex}")
    return False


def _choose_stripe_and_pay(app, step, payment) -> None:
    """选择信用卡/Stripe 支付方式并用测试卡填表提交。

    Stripe 表单字段在 WebView/原生混排中位置不固定,这里按 EditText 顺序 + 文本提示启发式填入,
    并实时记录每步,失败时不静默(交由后续界面/DB 断言反映真实结果)。
    """
    from appium.webdriver.common.appiumby import AppiumBy

    # 选支付方式入口(可能已直接进入 Stripe,故失败也继续)
    chosen = False
    for kw in CARD_ENTRY_KW:
        if app.tap_text(kw):
            step(f"已选择支付方式入口: 命中关键词「{kw}」")
            chosen = True
            time.sleep(3)
            break
    if not chosen:
        step("未显式找到信用卡/Stripe 入口(可能已在支付表单),继续尝试填表")

    time.sleep(2)
    _save_shot(app, "stripe_form.png")

    # 邮箱(若有邮箱输入框)
    try:
        edits = app.driver.find_elements(AppiumBy.CLASS_NAME, "android.widget.EditText")
    except Exception as e:
        edits = []
        step(f"读取输入框失败: {e}")
    step(f"当前界面 EditText 输入框 {len(edits)} 个")

    if not edits:
        step("未发现可填的输入框,无法继续 Stripe 填表(支付表单可能未出现)")
        return

    def _hint(el) -> str:
        for attr in ("content-desc", "text", "hint", "resource-id"):
            try:
                v = el.get_attribute(attr)
            except Exception:
                v = None
            if v:
                return v.lower()
        return ""

    # 逐个输入框按提示分类填入;无法识别的按经典顺序兜底(卡号->有效期->CVC)
    filled = {"card": False, "exp": False, "cvc": False, "email": False, "zip": False}
    exp = f"{payment.card_exp_month}{payment.card_exp_year}"  # 形如 1234
    seq = []  # 记录待按顺序兜底填的框
    for el in edits:
        h = _hint(el)
        try:
            if (("card" in h or "卡号" in h or "number" in h) and not filled["card"]):
                el.clear(); el.send_keys(payment.card_number); filled["card"] = True
                step("已填 卡号")
            elif (("exp" in h or "有效期" in h or "mm" in h or "date" in h) and not filled["exp"]):
                el.clear(); el.send_keys(exp); filled["exp"] = True
                step("已填 有效期")
            elif (("cvc" in h or "cvv" in h or "安全码" in h) and not filled["cvc"]):
                el.clear(); el.send_keys(payment.card_cvc); filled["cvc"] = True
                step("已填 CVC")
            elif (("mail" in h or "邮箱" in h or "email" in h) and not filled["email"]):
                el.clear(); el.send_keys(payment.email); filled["email"] = True
                step("已填 邮箱")
            elif (("zip" in h or "postal" in h or "邮编" in h) and not filled["zip"]):
                el.clear(); el.send_keys("12345"); filled["zip"] = True
                step("已填 邮编")
            else:
                seq.append(el)
        except Exception as e:
            step(f"填写输入框异常({h!r}): {e}")

    # 兜底:对未识别的框按 卡号->有效期->CVC 顺序补齐
    order = [("card", payment.card_number), ("exp", exp), ("cvc", payment.card_cvc)]
    for el in seq:
        for key, val in order:
            if not filled[key]:
                try:
                    el.clear(); el.send_keys(val); filled[key] = True
                    step(f"兜底按顺序填入 {key}")
                except Exception as e:
                    step(f"兜底填入 {key} 异常: {e}")
                break

    step(f"Stripe 表单填写情况: {filled}")
    _save_shot(app, "stripe_filled.png")

    # 收起键盘,点击提交/支付
    try:
        app.driver.hide_keyboard()
    except Exception:
        pass
    time.sleep(1)
    submitted = False
    for kw in ["支付", "立即支付", "确认支付", "提交", "确定", "pay", "submit", "确认"]:
        if app.tap_text(kw):
            step(f"已点击支付提交按钮: 命中「{kw}」")
            submitted = True
            break
    if not submitted:
        # 兜底点底部按钮
        submitted = _tap_bottom_gold_button(app, step)
    step(f"支付提交动作完成 = {submitted},等待支付结果...")
    time.sleep(8)  # 等待 Stripe 处理 / 回跳


# --------------------------------------------------------------------------- #
# DB 辅助
# --------------------------------------------------------------------------- #
def _find_table_db(db, table: str):
    """在已配置的库里找哪个库含目标表(直接试探性查询,跨 mysql/pg/sqlite 通用)。"""
    for name in db.names():
        try:
            db.query(name, f"SELECT 1 FROM {table} LIMIT 1")
            return name
        except Exception:
            continue
    return None


def _latest_sub_row(db, name: str, table: str):
    """取该表最新一条记录的 pay_amount/dollar/status。尝试常见排序列,失败则不排序。"""
    for oc in ORDER_COLS:
        try:
            rows = db.query(
                name,
                f"SELECT pay_amount, dollar, status FROM {table} ORDER BY {oc} DESC LIMIT 1",
            )
            return (rows[0] if rows else None), oc
        except Exception:
            continue
    try:
        rows = db.query(name, f"SELECT pay_amount, dollar, status FROM {table} LIMIT 1")
        return (rows[0] if rows else None), None
    except Exception:
        return None, None


# --------------------------------------------------------------------------- #
# 用例 1:UI 端到端(选剧 -> 卡点集 -> 底部金色按钮 -> Stripe 支付)
# --------------------------------------------------------------------------- #
def test_select_drama_pay_subscription_with_stripe(app, step, payment):
    step("导航到首页(已知起点)")
    assert ensure_home_page(app, step), \
        f"无法导航到首页,当前 Activity={app.current_activity()}"

    step("在首页随便选一部剧,进入剧集播放页")
    _save_shot(app, "home.png")
    assert _enter_drama(app, step), \
        f"未能进入剧集页(ReelTheaterActivity),当前 Activity={app.current_activity()}"
    step(f"已进入剧集页: {app.current_activity()}")

    step("在剧集页上滑寻找卡点集(付费面板)")
    found = _find_paywall(app, step)
    _save_shot(app, "paywall.png")
    assert found, (
        "上滑到上限仍未出现卡点集付费面板。"
        f"当前界面文本: {app.find_texts()[:30]}"
    )
    step("已到达卡点集付费面板")

    step("校验付费面板布局(上订阅下内购,辅助断言)")
    _verify_panel_layout(app, step)

    step("选择底部金色按钮(主付费 CTA)")
    tapped = _tap_bottom_gold_button(app, step)
    assert tapped, "未能点击底部金色按钮(主付费 CTA)"
    time.sleep(3)
    _save_shot(app, "after_gold_btn.png")
    step(f"点击底部金色按钮后 Activity={app.current_activity()}")

    step("选择信用卡 / Stripe 并使用测试卡支付")
    _choose_stripe_and_pay(app, step, payment)

    step("读取支付结果界面")
    texts = app.find_texts()
    _save_shot(app, "pay_result.png")
    joined = " ".join(texts)
    success = any(k in joined for k in SUCCESS_KW)
    step(f"界面成功信号 = {success};文本片段: {texts[:30]}")
    # 不把结论写死:界面出现成功信号即通过;否则提示需结合 DB 用例判断
    assert success, (
        "支付后界面未检测到成功信号(支付可能失败或文案不同)。"
        f"当前文本: {texts[:30]}。请结合 DB 校验用例确认 hi_subscription_user 是否落库。"
    )
    step("✅ 界面检测到支付成功信号")


# --------------------------------------------------------------------------- #
# 用例 2:数据库校验(支付落库 hi_subscription_user)
# --------------------------------------------------------------------------- #
def test_hi_subscription_user_after_payment(app, step, db):
    step("检查是否已配置数据库")
    if not db.names():
        step("config.databases 为空,跳过数据库校验(请在 config.yaml 的 databases 段配置后再跑)")
        pytest.skip("未配置任何数据库(config.yaml databases 段为空),无法做 hi_subscription_user 校验")

    step(f"可用数据库:\n{db.describe()}")
    step(f"定位包含表 {SUB_TABLE} 的数据库")
    name = _find_table_db(db, SUB_TABLE)
    assert name, f"在已配置的库 {db.names()} 中均未找到表 {SUB_TABLE}"
    step(f"表 {SUB_TABLE} 位于库「{name}」")

    step("查询最新一条订阅记录")
    row, order_col = _latest_sub_row(db, name, SUB_TABLE)
    step(f"排序列={order_col!r},最新记录={row}")
    assert row is not None, f"{SUB_TABLE} 表中没有任何记录(支付可能未落库)"

    step("校验 pay_amount / dollar / status")
    pay_amount = row.get("pay_amount")
    dollar = row.get("dollar")
    status = row.get("status")

    # pay_amount:应有值且 > 0
    assert pay_amount is not None, "pay_amount 为 NULL"
    try:
        assert float(pay_amount) > 0, f"pay_amount 应 > 0,实际 {pay_amount}"
    except (TypeError, ValueError):
        pytest.fail(f"pay_amount 非数值: {pay_amount!r}")

    # dollar:应有值(币种或金额,非空)
    assert dollar is not None and str(dollar).strip() != "", f"dollar 字段为空: {dollar!r}"

    # status:应为 1(支付成功)
    try:
        status_val = int(status)
    except (TypeError, ValueError):
        pytest.fail(f"status 非整数,无法判断: {status!r}")
    assert status_val == 1, f"status 应为 1(支付成功),实际 {status_val}"

    step(f"✅ DB 校验通过:pay_amount={pay_amount},dollar={dollar},status={status_val}")
