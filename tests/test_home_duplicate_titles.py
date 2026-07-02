"""首页短剧名称重复性检测 —— 真机 Appium 测试。

需求:检测「首页」(发现 tab)的短剧卡片是否存在重复的短剧名称。

实现要点(沿用 tests/test_recharge_page.py 的风格):
- 复用 conftest 的 `app` 夹具拿到已连接会话;
- 因为 no_reset=True,app 状态跨会话保留,所以先 `ensure_home_page` 导航到已知起点(发现 tab);
- 短剧名称对应元素 resource-id 结尾为 `shorts_name_tv`(探查得到);
  区别于 `title_tv`(栏目标题:ranking/new/...)、`tvEpisodeLabel`/`tvLabelStyle`(题材/会员标签);
- 通过解析 page_source(XML)收集标题,避免滚动时 StaleObjectException;
- 边滚动边收集;为消除滚动重叠造成的「同一张卡被拍到两次」误判,
  只有当某名称「消失后又重新出现(非相邻屏)」或「同一屏内出现多次」时,才判定为真正重复;
- 关键步骤截图存到 artifacts/。
"""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter

ARTIFACTS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "artifacts")

TITLE_RID_SUFFIX = "shorts_name_tv"  # 短剧卡片名称的 resource-id 结尾


def _shot(app, name: str) -> None:
    os.makedirs(ARTIFACTS, exist_ok=True)
    app.screenshot(os.path.join(ARTIFACTS, name))


def ensure_home_page(app, retries: int = 5) -> bool:
    """导航到「首页/发现」tab(以底部 tab「发现」被选中、且出现短剧卡片为标志)。"""
    for _ in range(retries):
        texts = app.find_texts()
        # 底部存在「发现」tab 时点击进入首页
        if "发现" in texts:
            app.tap_text("发现", exact=True)
            time.sleep(2.5)
            if _collect_titles_on_screen(app):
                return True
        # 可能停留在某个子页面,先返回
        app.back()
        time.sleep(1.5)
    return bool(_collect_titles_on_screen(app))


def _collect_titles_on_screen(app) -> list[str]:
    """解析当前 page_source,返回本屏可见的短剧名称(按出现顺序,保留重复)。"""
    try:
        xml = app.page_source()
    except Exception:
        return []
    titles: list[str] = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        # 退化方案:正则直接抓属性
        pat = re.compile(
            r'resource-id="[^"]*%s"[^>]*\btext="([^"]*)"' % re.escape(TITLE_RID_SUFFIX)
        )
        return [m for m in pat.findall(xml) if m.strip()]
    for node in root.iter():
        rid = node.attrib.get("resource-id", "")
        txt = (node.attrib.get("text") or "").strip()
        if rid.endswith(TITLE_RID_SUFFIX) and txt:
            titles.append(txt)
    return titles


def _swipe_up(app) -> None:
    """向上滑动一屏(露出下方内容)。"""
    w, h = app.window_size()
    app.driver.swipe(w // 2, int(h * 0.78), w // 2, int(h * 0.28), 600)


def test_home_no_duplicate_drama_titles(app):
    """首页(发现 tab)滚动浏览,断言不存在重复的短剧名称。"""
    assert ensure_home_page(app), "无法导航到首页(发现 tab),或首页未出现短剧卡片"
    _shot(app, "home_dup_01_start.png")

    all_titles: set[str] = set()       # 全局见过的名称
    prev_screen: set[str] = set()      # 上一屏的名称集合(用于排除滚动重叠)
    duplicates: set[str] = set()       # 判定为真正重复的名称
    dup_evidence: list[str] = []       # 重复证据描述

    max_scrolls = 18
    stale_rounds = 0
    for i in range(max_scrolls):
        cur_list = _collect_titles_on_screen(app)
        cur_set = set(cur_list)

        # 1) 同一屏内出现多次 -> 真正重复
        for name, cnt in Counter(cur_list).items():
            if cnt > 1 and name not in duplicates:
                duplicates.add(name)
                dup_evidence.append(f"「{name}」在同一屏内出现 {cnt} 次(第 {i+1} 屏)")

        # 2) 之前见过、但不在上一屏(消失后又重现)-> 真正重复
        for name in cur_set:
            if name in all_titles and name not in prev_screen and name not in duplicates:
                duplicates.add(name)
                dup_evidence.append(f"「{name}」滚动后再次出现(第 {i+1} 屏,非相邻屏重现)")

        new_names = cur_set - all_titles
        all_titles |= cur_set

        if not new_names:
            stale_rounds += 1
            if stale_rounds >= 2:  # 连续两屏没有新内容,认为已到底
                break
        else:
            stale_rounds = 0

        prev_screen = cur_set
        _swipe_up(app)
        time.sleep(1.8)

    print(f"[home-dup] 共采集到 {len(all_titles)} 个不同短剧名称")
    print(f"[home-dup] 名称样例: {sorted(all_titles)[:20]}")
    if duplicates:
        _shot(app, "home_dup_99_found.png")
        print("[home-dup] 检测到重复:")
        for ev in dup_evidence:
            print("   - " + ev)

    # 至少要真正采集到一些短剧名称,否则说明没真正测到首页
    assert all_titles, "首页未采集到任何短剧名称,无法判定重复性"

    assert not duplicates, (
        f"首页存在重复短剧名称 {sorted(duplicates)};证据: {dup_evidence}"
    )
