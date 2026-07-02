"""卡点集 -> 金色按钮(USD$) -> Stripe 订阅 -> 校验 hi_subscription_user 表。

需求覆盖(平台 android):
1. 在首页**随便**选一部剧,进入剧集(播放)页;
2. 上滑切集,滑到「卡点集」(锁定集,弹出付费面板);
3. 点击底部**金色主按钮(USD$ X.XX)** —— 走 Stripe 订阅;
4. 处理测试态订阅(测试包为「点击即订阅成功」弹窗,确认订阅;若出现真实
   Stripe 信用卡表单则填测试卡);
5. 支付完成后,查询 storyreel 库 hi_subscription_user 表,校验新订阅记录的
   pay_amount(>0)、dollar(非空)、status=1。

—— 第 4 次修正要点(看失败日志后)——
上一版**只点带「会员专属」角标的剧卡**,但实测首页 text_elements() 里
**根本没有「会员专属」角标**(连续 6 轮「检测到会员专属剧卡 0 张」-> 一部剧都没进 ->
reach_subscription_paywall 直接 False)。根因:把"进哪部剧"绑死在一个不存在的角标上。

修正:回归原始需求「随便选一部剧」。不再依赖任何角标文本,改为:
- 在首页(发现 tab)用 **网格几何坐标 + 文本节点位置** 生成一批候选点击点,
  逐个 `driver.tap` 进剧(剧卡外层容器在无障碍树里可能不可点,直接按坐标点海报);
- 进入 ReelTheaterActivity 后 **上滑切集**,直到弹出**订阅**付费面板;
- 任意一部剧滑到订阅面板即可(短剧 app 的卡点集会弹「上订阅下内购」面板)。

定位金色按钮 / 确认订阅 / DB 校验逻辑沿用知识库经验(见 SKILL.md 第 5/6/7 节)。
"""
from __future__ import annotations

import re
import time

# 订阅付费面板(我们要的那个)的强信号
SUB_PANEL_SIGNALS = ["周卡", "年卡", "月卡", "会员", "自动续费", "随时取消", "续费", "解锁所有"]
# 任意付费面板都会出现的通用信号(用于"是否到了某种付费面板")
ANY_PANEL_SIGNALS = ["价格:", "价格：", "应用内购买", "自动解锁剧集", "解锁所有剧集", "解锁本集"]
# 金额文字特征(USD$ / US$ / $)
MONEY_RE = re.compile(r"(USD\s*\$|US\$|\$)")

# 首页底部导航 / 常见非剧名文本(生成点击点时排除)
HOME_NON_DRAMA = {
    "发现", "短剧", "奖励", "追剧", "我的", "搜索", "更多", "全部",
    "首页", "排行榜", "分类", "最近观看", "为你推荐", "热播榜",
}

# hi_subscription_user 表必须校验的列(需求指定)
REQUIRED_DB_COLS = ["pay_amount", "dollar", "status"]


# --------------------------------------------------------------------------- #
# 导航辅助
# --------------------------------------------------------------------------- #
def ensure_home(app, step, retries: int = 8) -> bool:
    """导航回首页(ReelHubActivity)。no_reset 下与初始状态无关。"""
    time.sleep(1.5)
    for i in range(retries):
        act = app.current_activity() or ""
        if "ReelHubActivity" in act:
            # 切到「发现」tab(剧卡网格在这里),便于点剧
            if app.tap_text("发现", exact=True):
                time.sleep(1.5)
            return True
        step(f"尚未到首页(第{i+1}次),当前 Activity={act},返回上一层")
        app.back()
        time.sleep(1.8)
    return "ReelHubActivity" in (app.current_activity() or "")


def _in_theater(app) -> bool:
    act = app.current_activity() or ""
    return "Theater" in act or "theater" in act


def _home_tap_points(app):
    """生成首页(发现 tab)上一批候选剧卡点击点。

    不依赖任何角标文本。两个来源合并:
    (a) 文本节点:内容区里的剧名等文本(剧名一般在海报下方),点其上方落到海报主体;
    (b) 网格几何:3 列网格的若干行列中心点,作为兜底(很多剧卡容器本身不带文字)。
    去重后返回 [(x, y), ...]。
    """
    w, h = app.window_size()
    points: list[tuple[int, int]] = []

    # (a) 内容区文本节点 -> 点其上方海报主体
    els = app.text_elements()
    for e in els:
        if not (h * 0.15 < e["cy"] < h * 0.85):
            continue
        t = e["text"].strip()
        if t in HOME_NON_DRAMA or len(t) < 2:
            continue
        if MONEY_RE.search(t):  # 价格类文本不是剧卡
            continue
        x = e["cx"]
        y = max(int(e["cy"] - h * 0.05), int(h * 0.18))
        points.append((x, y))

    # (b) 网格几何兜底:3 列 x 3 行海报中心
    for ry in (0.30, 0.48, 0.66):
        for rx in (0.17, 0.50, 0.83):
            points.append((int(w * rx), int(h * ry)))

    # 去重(坐标接近的视为同一张卡)
    dedup: list[tuple[int, int]] = []
    for p in points:
        if all(abs(p[0] - q[0]) > w * 0.10 or abs(p[1] - q[1]) > h * 0.06 for q in dedup):
            dedup.append(p)
    return dedup


def find_subscription_paywall(app, step, max_swipes: int = 12) -> bool:
    """在剧集页上滑切集,直到出现**订阅**付费面板(周卡/年卡/会员 等 + 金额)。"""
    for i in range(max_swipes):
        texts = app.find_texts()
        joined = " ".join(texts)
        has_sub = any(s in joined for s in SUB_PANEL_SIGNALS)
        has_money = any(MONEY_RE.search(t) for t in texts)
        if has_sub and has_money:
            step(f"第{i+1}次检测:命中订阅付费面板(sub={has_sub} money={has_money})")
            return True
        # 命中了金币内购面板但不是订阅面板:这部剧不走订阅,放弃换下一部
        if any(s in joined for s in ANY_PANEL_SIGNALS) and not has_sub:
            step(f"第{i+1}次:出现的是金币内购面板(非订阅),放弃本剧")
            return False
        if not _in_theater(app):
            step(f"已离开剧集页(Activity={app.current_activity()}),停止本剧查找")
            return False
        step(f"第{i+1}次未见订阅面板,上滑切下一集(可见文本{len(texts)}条)")
        app.swipe_up()
        time.sleep(2.5)
    return False


def reach_subscription_paywall(app, step, max_tries: int = 8) -> bool:
    """随便选剧:逐个候选点击点进剧 -> 上滑到订阅付费面板。"""
    if not ensure_home(app, step):
        step("无法回到首页,放弃")
        return False

    points = _home_tap_points(app)
    step(f"首页生成 {len(points)} 个候选剧卡点击点(随便选剧,不依赖角标)")
    if not points:
        return False

    tried = 0
    for (x, y) in points:
        if tried >= max_tries:
            break
        tried += 1
        # 每次先回到首页已知起点
        if not ensure_home(app, step):
            continue
        before = app.current_activity() or ""
        step(f"尝试第{tried}部:点击剧卡 @({x},{y})(before={before})")
        app.driver.tap([(x, y)])
        time.sleep(3.0)
        act = app.current_activity() or ""
        if not _in_theater(app):
            step(f"未进入剧集页(Activity={act}),返回首页换下一个点")
            continue
        step(f"已进入剧集页 Activity={act},开始上滑找订阅付费面板")
        if find_subscription_paywall(app, step):
            return True
        step(f"第{tried}部未出现订阅面板,返回首页换一部")
    return False


def tap_golden_usd_button(app, step):
    """定位并点击底部金色主按钮(USD$ X.XX,在 G Pay 右侧)。返回命中节点。"""
    w, h = app.window_size()
    els = app.text_elements()
    # 底部区域(屏幕下 ~40%)且带金额符号的节点;排除说明性文字
    cands = [
        e for e in els
        if e["cy"] > h * 0.60
        and MONEY_RE.search(e["text"])
        and not any(s in e["text"] for s in ["价格", "余额", "应用内购买"])
    ]
    step(f"底部金额型候选节点 {len(cands)} 个: {[c['text'] for c in cands]}")
    if not cands:
        return None
    # 金色 CTA 显示「USD$ ...」;优先含 USD/US$ 的节点,其次取底部偏右、最靠下的
    usd = [
        e for e in cands
        if "USD" in e["text"].upper() or "US$" in e["text"]
    ]
    if usd:
        target = max(usd, key=lambda e: e["cy"])
    else:
        right = [e for e in cands if e["cx"] > w * 0.45] or cands
        target = max(right, key=lambda e: e["cy"])
    step(f"点击金色主按钮: text={target['text']!r} @({target['cx']},{target['cy']})")
    app.driver.tap([(target["cx"], target["cy"])])
    time.sleep(3.0)
    return target


def confirm_subscription(app, step, payment) -> bool:
    """处理点金色按钮后的支付流程。

    - 测试态弹窗(「点击即订阅成功」): 点「确定订阅」,绝不点「掉单测试」;
    - 若出现真实 Stripe 信用卡表单(EditText): 填测试卡并提交。
    返回是否触发了确认动作。
    """
    from appium.webdriver.common.appiumby import AppiumBy

    time.sleep(1.5)

    # 优先识别测试态确认弹窗
    texts = app.find_texts()
    joined = " ".join(texts)
    if "确定订阅" in joined or "测试subscription" in joined or "点击即可" in joined:
        step("识别到测试态订阅弹窗,点击「确定订阅」(避免误点「掉单测试」)")
        if app.tap_text("确定订阅", exact=False):
            time.sleep(3.0)
            return True

    # 真实 Stripe 表单?
    edits = app.driver.find_elements(AppiumBy.CLASS_NAME, "android.widget.EditText")
    if edits:
        step(f"出现 {len(edits)} 个输入框,按顺序填入 Stripe 测试卡")
        values = [
            payment.card_number,
            f"{payment.card_exp_month}/{payment.card_exp_year}",
            payment.card_cvc,
        ]
        for el, val in zip(edits, values):
            try:
                el.click()
                el.clear()
                el.send_keys(val)
                step(f"填入: {val}")
                time.sleep(0.6)
            except Exception as ex:
                step(f"某输入框填写失败(忽略继续): {ex}")
        try:
            app.driver.hide_keyboard()
        except Exception:
            pass
        time.sleep(1)
        for label in ("Pay", "立即支付", "确认支付", "确定订阅", "订阅", "Subscribe"):
            if app.tap_text(label, exact=False):
                step(f"提交支付,点击「{label}」")
                time.sleep(4)
                return True
        step("已填卡但未找到提交按钮,等待页面自处理")
        time.sleep(3)
        return True

    # 兜底:再扫一遍确认类按钮(只认订阅/支付,不认含"掉单"的按钮)
    for label in ("确定订阅", "确认订阅", "立即订阅", "确认支付", "立即支付", "订阅"):
        if label in joined and app.tap_text(label, exact=False):
            step(f"点击确认按钮「{label}」")
            time.sleep(3)
            return True

    step("未找到明确的订阅确认入口(以 DB 结果为准)")
    return False


# --------------------------------------------------------------------------- #
# DB 辅助
# --------------------------------------------------------------------------- #
def _discover_columns(db, step) -> list[str]:
    rows = db.query("storyreel", "SHOW COLUMNS FROM hi_subscription_user")
    cols = [r.get("Field") for r in rows if r.get("Field")]
    step(f"hi_subscription_user 列数={len(cols)}(含 pay_amount/dollar/status)")
    return cols


def _order_col(cols: list[str]) -> str:
    """挑一个用于"取最新记录"的排序列:优先 id,其次时间类列。"""
    lower = {c.lower(): c for c in cols}
    for cand in ("id", "subscription_id", "sub_id"):
        if cand in lower:
            return lower[cand]
    for c in cols:
        if re.search(r"(create|update|pay|order|add).*time|time.*(create|update)|_at$", c.lower()):
            return c
    return cols[0]


# --------------------------------------------------------------------------- #
# 用例
# --------------------------------------------------------------------------- #
def test_locked_episode_stripe_subscribe(app, step, payment, db):
    """端到端:卡点集订阅(USD$ 金色按钮 + Stripe 测试)后校验 hi_subscription_user。"""
    # ---- DB 预检 + 基线快照 ----
    step("DB 预检:确认 storyreel 库与 hi_subscription_user 表结构")
    cols = _discover_columns(db, step)
    missing = [c for c in REQUIRED_DB_COLS if c not in cols]
    assert not missing, f"hi_subscription_user 缺少需校验的列: {missing};实际列: {cols}"
    order_col = _order_col(cols)
    step(f"使用排序列「{order_col}」捕获支付前基线")
    baseline_max = db.scalar(
        "storyreel", f"SELECT MAX(`{order_col}`) AS m FROM hi_subscription_user"
    )
    baseline_paid = db.scalar(
        "storyreel", "SELECT COUNT(*) FROM hi_subscription_user WHERE status = 1"
    )
    step(f"基线: MAX({order_col})={baseline_max}, status=1 记录数={baseline_paid}")

    # ---- 1~3. 导航首页 -> 随便选一部剧进剧集页 -> 上滑到订阅付费面板 ----
    step("导航到首页(ReelHubActivity)")
    assert ensure_home(app, step), f"无法导航到首页,当前 Activity={app.current_activity()}"

    step("随便选剧:逐个候选点进剧并上滑到「订阅付费面板」")
    assert reach_subscription_paywall(app, step), (
        "未能到达订阅付费面板(订阅信号 + 金额)。"
        f"当前 Activity={app.current_activity()}, 文本: {app.find_texts()[:25]}"
    )

    panel_texts = list(set(app.find_texts()))
    step(f"已到订阅付费面板,面板文本(节选): {panel_texts[:25]}")

    # ---- 4. 点击底部金色主按钮(USD$) ----
    step("定位并点击底部金色主按钮(USD$ 金额,G Pay 右侧)")
    target = tap_golden_usd_button(app, step)
    assert target is not None, (
        "底部未定位到金色 USD$ 按钮。"
        f"面板文本: {panel_texts[:25]}"
    )

    # ---- 5. 确认订阅 / Stripe 支付 ----
    step("处理订阅确认(测试态弹窗点「确定订阅」;若有 Stripe 表单则填测试卡)")
    confirm_subscription(app, step, payment)
    step("等待支付回调与服务端落库")
    time.sleep(8)

    after_texts = app.find_texts()
    ui_left_panel = not any(s in " ".join(after_texts) for s in ANY_PANEL_SIGNALS)
    step(f"界面侧:是否已离开付费面板={ui_left_panel}, 当前 Activity={app.current_activity()}")

    # ---- 6. DB 强校验:新增 status=1 的订阅记录 + pay_amount/dollar ----
    step("DB 校验:轮询 hi_subscription_user 是否出现新的 status=1 记录")
    new_rows = []
    for attempt in range(6):  # 最多再等 ~18s,应对落库延迟
        if baseline_max is None:
            new_rows = db.query(
                "storyreel",
                "SELECT * FROM hi_subscription_user WHERE status = 1 "
                f"ORDER BY `{order_col}` DESC LIMIT 10",
            )
        else:
            new_rows = db.query(
                "storyreel",
                f"SELECT * FROM hi_subscription_user WHERE `{order_col}` > :b AND status = 1 "
                f"ORDER BY `{order_col}` DESC LIMIT 10",
                {"b": baseline_max},
            )
        if new_rows:
            break
        step(f"第{attempt+1}次未查到新 status=1 记录,等待 3s 重试")
        time.sleep(3)

    after_paid = db.scalar(
        "storyreel", "SELECT COUNT(*) FROM hi_subscription_user WHERE status = 1"
    )
    step(f"支付后 status=1 记录数={after_paid}(基线 {baseline_paid});新增订阅记录 {len(new_rows)} 条")

    assert new_rows, (
        "支付后未在 hi_subscription_user 查到新的 status=1 订阅记录。"
        f"基线 MAX({order_col})={baseline_max}, status=1 由 {baseline_paid} -> {after_paid}。"
        f"可能订阅未真正成功(测试包不确定性)或落库延迟。界面文本: {after_texts[:20]}"
    )

    row = new_rows[0]
    step(f"命中新订阅记录: {row}")

    # status 必须为 1
    assert int(row["status"]) == 1, f"订阅记录 status 期望=1,实际={row['status']}"

    # pay_amount 必须 > 0
    pay_amount = row["pay_amount"]
    assert pay_amount is not None and float(pay_amount) > 0, (
        f"pay_amount 期望为正数,实际={pay_amount}"
    )

    # dollar(币种/金额)必须非空
    dollar = row["dollar"]
    assert dollar is not None and str(dollar).strip() != "", (
        f"dollar 字段期望非空,实际={dollar!r}"
    )

    step(
        f"✅ DB 校验通过: status={row['status']}, pay_amount={pay_amount}, dollar={dollar}"
    )
