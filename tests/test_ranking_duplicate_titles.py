"""首页「ranking」tab 短剧名称重复性检测 —— 真机 Appium 测试。

需求:检测「首页(发现 tab)」顶部「ranking」内容 tab 下,短剧卡片是否存在重复的短剧名称。

实现要点(沿用 tests/test_home_duplicate_titles.py / test_recharge_page.py 的风格):
- 复用 conftest 的 `app` 夹具拿到已连接会话;
- 因为 no_reset=True,app 状态跨会话保留,所以先 `ensure_ranking_tab` 导航到已知起点:
  底部「发现」tab -> 顶部「ranking」内容 tab;
- 顶部内容 tab 的 resource-id 结尾为 `title_tv`(探查得到:lncode_测试tab / ranking /
  original_tab / new 都是 title_tv);短剧名称的 resource-id 结尾为 `shorts_name_tv`;
- 通过解析 page_source(XML)收集短剧名称,避免滚动时 StaleObjectException;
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
TAB_RID_SUFFIX = "title_tv"          # 顶部内容 tab(ranking/new/...)的 resource-id 结尾
RANKING_TAB = "ranking"              # 目标内容 tab 的文本


def _shot(app, name: str) -> None:
    os.makedirs(ARTIFACTS, exist_ok=True)
    app.screenshot(os.path.join(ARTIFACTS, name))


def _nodes_text_by_rid_suffix(app, suffix: str) -> list[str]:
    """解析当前 page_source,返回 resource-id 以 suffix 结尾的节点文本(按出现顺序,保留重复)。"""
    try:
        xml = app.page_source()
    except Exception:
        return []
    out: list[str] = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        pat = re.compile(
            r'resource-id="[^"]*%s"[^>]*\btext="([^"]*)"' % re.escape(suffix)
        )
        return [m for m in pat.findall(xml) if m.strip()]
    for node in root.iter():
        rid = node.attrib.get("resource-id", "")
        txt = (node.attrib.get("text") or "").strip()
        if rid.endswith(suffix) and txt:
            out.append(txt)
    return out


def _collect_titles_on_screen(app) -> list[str]:
    """返回本屏可见的短剧名称(按出现顺序,保留重复)。"""
    return _nodes_text_by_rid_suffix(app, TITLE_RID_SUFFIX)


def ensure_ranking_tab(app, retries: int = 5) -> bool:
    """导航到「发现」tab,并选中顶部「ranking」内容 tab。

    标志:页面顶部存在文本为 ranking 的 title_tv,且出现短剧卡片。
    """
    for _ in range(retries):
        texts = app.find_texts()
        # 1) 先确保在「发现」首页
        if "发现" in texts:
            app.tap_text("发现", exact=True)
            time.sleep(2.5)
        # 2) 选中顶部 ranking tab
        top_tabs = _nodes_text_by_rid_suffix(app, TAB_RID_SUFFIX)
        if RANKING_TAB in top_tabs:
            app.tap_text(RANKING_TAB, exact=True)
            time.sleep(2.5)
            if _collect_titles_on_screen(app):
                return True
        # 3) 可能停在子页面,返回后重试
        app.back()
        time.sleep(1.5)
    # 最后一搏:当前已是 ranking 且有卡片
    return RANKING_TAB in _nodes_text_by_rid_suffix(app, TAB_RID_SUFFIX) and bool(
        _collect_titles_on_screen(app)
    )


def _swipe_up(app) -> None:
    """向上滑动(露出下方内容)。从内容区底部滑到顶部,避开顶部 tab 条,
    用较大行程 + 较长时长,确保 RecyclerView 真正前进而非误触横向 tab 翻页。"""
    w, h = app.window_size()
    app.driver.swipe(w // 2, int(h * 0.85), w // 2, int(h * 0.15), 800)


def test_ranking_tab_no_duplicate_drama_titles(app):
    """首页 ranking tab 滚动浏览,断言不存在重复的短剧名称。

    重复判定(两种,均已排除滚动重叠造成的误判):
    A. 同一屏内同一名称出现 >1 次(同时存在两张同名卡片)—— 最强证据;
    B. 某名称消失后,在「确有新内容滚出(全局唯一数已增长)」之后再次出现 ——
       证明是真正的前进式滚动中重复出现,而非短列表回弹/相邻屏重叠。
    """
    assert ensure_ranking_tab(app), "无法导航到首页 ranking tab,或该 tab 未出现短剧卡片"
    _shot(app, "ranking_dup_01_start.png")

    all_titles: set[str] = set()       # 全局见过的名称
    prev_screen: set[str] = set()      # 上一屏的名称集合(用于排除相邻屏重叠)
    last_seen_unique: dict[str, int] = {}  # 名称 -> 最后一次出现时的全局唯一数快照
    duplicates: set[str] = set()       # 判定为真正重复的名称
    dup_evidence: list[str] = []       # 重复证据描述

    max_scrolls = 20
    stale_rounds = 0
    screens_scanned = 0
    for i in range(max_scrolls):
        cur_list = _collect_titles_on_screen(app)
        cur_set = set(cur_list)
        if cur_list:
            screens_scanned += 1

        # A) 同一屏内出现多次 -> 真正重复(最强证据)
        for name, cnt in Counter(cur_list).items():
            if cnt > 1 and name not in duplicates:
                duplicates.add(name)
                dup_evidence.append(f"「{name}」在同一屏内出现 {cnt} 次(第 {i+1} 屏)")

        # B) 之前见过、不在上一屏、且自上次出现以来确有新内容滚出 -> 真正重复
        for name in cur_set:
            if (
                name in all_titles
                and name not in prev_screen
                and name not in duplicates
                and len(all_titles) > last_seen_unique.get(name, 0)
            ):
                duplicates.add(name)
                dup_evidence.append(
                    f"「{name}」滚动出新内容后再次出现(第 {i+1} 屏,非相邻屏重现)"
                )

        new_names = cur_set - all_titles
        all_titles |= cur_set
        # 更新每个本屏名称的「最后出现时的唯一数」快照
        for name in cur_set:
            last_seen_unique[name] = len(all_titles)

        if not new_names:
            # 可能是懒加载未就绪:多等一会再判定是否真的到底
            stale_rounds += 1
            if stale_rounds == 1:
                time.sleep(2.5)  # 给分页/瀑布流加载留时间
            if stale_rounds >= 3:  # 连续三屏(含额外等待)无新内容,认为已到底
                break
        else:
            stale_rounds = 0

        prev_screen = cur_set
        _swipe_up(app)
        time.sleep(2.2)  # 等列表稳定 + 懒加载

    print(f"[ranking-dup] 实际扫描 {screens_scanned} 屏,共采集到 {len(all_titles)} 个不同短剧名称")
    print(f"[ranking-dup] 名称样例: {sorted(all_titles)[:20]}")
    if duplicates:
        _shot(app, "ranking_dup_99_found.png")
        print("[ranking-dup] 检测到重复:")
        for ev in dup_evidence:
            print("   - " + ev)

    # 至少要真正采集到一些短剧名称,否则说明没真正测到 ranking tab
    assert all_titles, "ranking tab 未采集到任何短剧名称,无法判定重复性"

    assert not duplicates, (
        f"首页 ranking tab 存在重复短剧名称 {sorted(duplicates)};证据: {dup_evidence}"
    )
