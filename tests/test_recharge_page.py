"""充值相关用例 —— 真机 Appium 测试(含真实点击跳转 + 分步日志)。

风格范例(供 Kiro 参考):
- 用 `app` 夹具拿到已连接会话;`step` 夹具记录分步日志(进报告/控制台)。
- 因为 no_reset=True,先 `ensure_account_page` 导航到已知起点。
- 截图由 conftest 的 pytest-html 钩子自动内嵌,无需手动截图。
"""
from __future__ import annotations

import time


def ensure_account_page(app, step=None, retries: int = 5) -> bool:
    """把 app 导航回「我的/账号」页(以「我的钱包」为标志),与初始状态无关。"""
    time.sleep(2)  # 初始等待页面加载,避免误判
    for i in range(retries):
        texts = app.find_texts()
        if "我的钱包" in texts:
            return True
        if step:
            step(f"尚未到账号页(第{i+1}次),当前 Activity={app.current_activity()}")
        # 主页底部有「我的」tab -> 点它进账号页,并多等一会加载
        if app.tap_text("我的", exact=True):
            time.sleep(2.5)
            if "我的钱包" in app.find_texts():
                return True
        else:
            # 不在主页(可能在子页面),返回上一层再试
            app.back()
            time.sleep(1.5)
    return "我的钱包" in app.find_texts()


def test_recharge_button_present(app, step):
    """账号/钱包区域应展示「充值」按钮。"""
    step("导航到账号页")
    assert ensure_account_page(app, step), "无法导航到账号页"
    step("已进入账号页,读取当前界面文本")
    texts = app.find_texts()
    step(f"界面共 {len(texts)} 条可见文本,检查是否包含「充值」")
    assert "充值" in texts, f"未在账号页找到「充值」按钮,实际文本: {texts[:30]}"
    step("✅ 已找到「充值」按钮")


def test_recharge_page_bottom_buttons(app, step):
    """进入充值页,检查底部按钮:预期为横向双按钮样式(两个并排)。"""
    step("导航到账号页")
    assert ensure_account_page(app, step), "无法导航到账号页"

    step("点击「充值」按钮,进入充值页")
    before = app.current_activity()
    assert app.tap_text("充值", exact=True), "点击「充值」按钮失败"
    time.sleep(3)
    after = app.current_activity()
    step(f"页面已跳转: {before} -> {after}")
    assert after != before, f"点击充值后页面未跳转(仍在 {after})"

    step("扫描页面所有可点击元素")
    w, h = app.window_size()
    clickables = app.clickable_elements()
    step(f"全屏可点击元素共 {len(clickables)} 个,屏幕高 {h}")

    # 取底部区域(y 中心 > 屏幕 80%)的可点击元素
    bottom = [e for e in clickables if e["cy"] > h * 0.80]
    step(f"底部区域(y>{int(h*0.8)})可点击元素 {len(bottom)} 个")
    for e in bottom:
        step(f"  底部按钮: x={e['x1']}-{e['x2']} y={e['y1']}-{e['y2']} cls={e['cls']} text={e['text']!r}")

    # 检测"横向双按钮":同一行(y 范围重叠)且左右并排(x 不重叠)的两个按钮
    pairs = _find_horizontal_pairs(bottom)
    step(f"检测到横向并排按钮组合 {len(pairs)} 组")

    btn_count = len(bottom)
    step(f"结论:底部展示按钮数量 = {btn_count};是否存在横向双按钮 = {bool(pairs)}")

    # 预期:底部存在一组横向双按钮
    assert pairs, (
        f"底部未检测到横向双按钮样式。底部按钮 {btn_count} 个,"
        f"坐标: {[(e['x1'], e['x2'], e['y1'], e['y2']) for e in bottom]}"
    )
    step("✅ 符合预期:底部为横向双按钮样式")

    app.back()
    time.sleep(1)


def test_wallet_section_present(app, step):
    """账号页应展示「我的钱包」及金币/奖励币。"""
    step("导航到账号页")
    assert ensure_account_page(app, step), "无法导航到账号页"
    texts = app.find_texts()
    step("校验「我的钱包」「金币」「奖励币」是否展示")
    assert "我的钱包" in texts, f"未找到「我的钱包」,实际: {texts[:30]}"
    assert "金币" in texts and "奖励币" in texts
    step("✅ 钱包区域展示正常")


def _find_horizontal_pairs(elements, y_overlap_ratio: float = 0.5):
    """从一组元素里找"横向并排"的成对按钮(y 范围重叠且 x 不重叠)。"""
    pairs = []
    for i in range(len(elements)):
        for j in range(i + 1, len(elements)):
            a, b = elements[i], elements[j]
            # y 方向重叠
            top = max(a["y1"], b["y1"])
            bot = min(a["y2"], b["y2"])
            overlap = bot - top
            min_h = min(a["y2"] - a["y1"], b["y2"] - b["y1"]) or 1
            if overlap <= 0 or overlap / min_h < y_overlap_ratio:
                continue
            # x 方向不重叠(真正左右并排)
            if a["x2"] <= b["x1"] or b["x2"] <= a["x1"]:
                pairs.append((a, b))
    return pairs
