"""首页「ranking」tab 短剧名称重复检测 —— 真机 Appium 测试(自包含)。

需求:测试首页 ranking tab 下面有没有重复的短剧名称,把重复的短剧名称发送给我。

风格遵循 .kiro/steering/appium-testing.md:
- 复用 conftest 的 `app` 夹具拿到已连接会话;不自己写连接代码;
- 用 `step` 夹具记录分步日志(进哪步、下一步做什么),日志会进 HTML 报告;
- 因 no_reset=True,用例开头先 `ensure_ranking_tab` 导航到已知起点
  (底部「发现」tab -> 顶部「ranking」内容 tab);
- 用 find_texts() / page_source() 做定位与断言。

实现要点(沿用本目录既有用例探查到的稳定事实):
- 短剧卡片名称的 resource-id 结尾为 `shorts_name_tv`;
- 顶部内容 tab(ranking / new / ...)的 resource-id 结尾为 `title_tv`,目标 tab 文本为小写 `ranking`;
- 通过解析 page_source(XML)采集名称,避免滚动时 StaleObjectException;
- 为排除「滚动重叠把同一张卡拍两次」的误判,只在以下两种情况判定为真正重复:
  A. 同一屏内同名出现 >1 次(同时存在两张同名卡片,最强证据);
  B. 某名称消失后、在确有新内容滚出之后再次出现(前进式滚动中的真正重复)。
- 结论不写死:断言真实反映界面;若存在重复,把重复清单打到标准输出并使断言失败。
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
RANKING_TAB = "ranking"              # 目标内容 tab 文本(小写)
HOME_TAB = "发现"                    # 底部「首页/发现」tab 文本


def _shot(app, name: str) -> None:
    """存证截图到 artifacts/(失败也不影响主流程)。"""
    try:
        os.makedirs(ARTIFACTS, exist_ok=True)
        app.screenshot(os.path.join(ARTIFACTS, name))
    except Exception:
        pass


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
        # 退化方案:XML 解析失败时用正则直接抓属性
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


def ensure_ranking_tab(app, step=None, retries: int = 5) -> bool:
    """导航到「发现」首页并选中顶部「ranking」内容 tab。

    标志:页面顶部存在文本为 ranking 的 title_tv,且出现短剧卡片(shorts_name_tv)。
    """
    time.sleep(2)  # 初始等待页面加载,避免误判
    for i in range(retries):
        texts = app.find_texts()
        if step:
            step(f"导航尝试第 {i+1} 次,当前 Activity={app.current_activity()}")
        # 1) 先确保在「发现」首页
        if HOME_TAB in texts:
            app.tap_text(HOME_TAB, exact=True)
            time.sleep(2.5)
        # 2) 选中顶部 ranking tab
        top_tabs = _nodes_text_by_rid_suffix(app, TAB_RID_SUFFIX)
        if RANKING_TAB in top_tabs:
            app.tap_text(RANKING_TAB, exact=True)
            time.sleep(2.5)
            if _collect_titles_on_screen(app):
                return True
        # 3) 可能停在子页面,返回上一层再试
        app.back()
        time.sleep(1.5)
    # 最后一搏:当前已是 ranking 且有卡片
    return RANKING_TAB in _nodes_text_by_rid_suffix(app, TAB_RID_SUFFIX) and bool(
        _collect_titles_on_screen(app)
    )


def _swipe_up(app) -> None:
    """向上滑动露出下方内容。优先用 mobile: scrollGesture,失败回退到原生 swipe。

    行程较大 + 时长较长,确保 RecyclerView 真正前进,而非误触顶部横向 tab 翻页。
    """
    w, h = app.window_size()
    try:
        app.driver.execute_script("mobile: scrollGesture", {
            "left": int(w * 0.1), "top": int(h * 0.20),
            "width": int(w * 0.8), "height": int(h * 0.60),
            "direction": "down", "percent": 1.0,
        })
    except Exception:
        try:
            app.driver.swipe(w // 2, int(h * 0.85), w // 2, int(h * 0.15), 800)
        except Exception:
            pass


def test_ranking_tab_duplicate_drama_names(app, step):
    """滚动浏览 ranking tab,采集全部短剧名称,输出重复清单并断言无重复。"""
    step("导航到首页(发现 tab)-> 顶部 ranking tab")
    assert ensure_ranking_tab(app, step), "无法导航到首页 ranking tab,或该 tab 未出现短剧卡片"
    step(f"已进入 ranking tab,当前 Activity={app.current_activity()}")
    _shot(app, "ranking_names_01_start.png")

    all_titles: set[str] = set()           # 全局见过的名称(去重)
    prev_screen: set[str] = set()          # 上一屏名称集合(排除相邻屏重叠)
    last_seen_unique: dict[str, int] = {}  # 名称 -> 最后一次出现时的全局唯一数快照
    duplicates: dict[str, list[str]] = {}  # 重复名称 -> 证据列表

    def _mark(name: str, evidence: str) -> None:
        if name not in duplicates:
            duplicates[name] = []
        duplicates[name].append(evidence)

    max_scrolls = 20
    stale_rounds = 0
    screens_scanned = 0
    step(f"开始边滚动边采集短剧名称(最多滚动 {max_scrolls} 屏)")
    for i in range(max_scrolls):
        cur_list = _collect_titles_on_screen(app)
        cur_set = set(cur_list)
        if cur_list:
            screens_scanned += 1

        # A) 同一屏内同名出现 >1 次 -> 真正重复(最强证据)
        for name, cnt in Counter(cur_list).items():
            if cnt > 1:
                _mark(name, f"同一屏内出现 {cnt} 次(第 {i+1} 屏)")

        # B) 之前见过、不在上一屏、且自上次出现后确有新内容滚出 -> 真正重复
        for name in cur_set:
            if (
                name in all_titles
                and name not in prev_screen
                and len(all_titles) > last_seen_unique.get(name, 0)
            ):
                _mark(name, f"滚出新内容后再次出现(第 {i+1} 屏,非相邻屏重现)")

        new_names = cur_set - all_titles
        all_titles |= cur_set
        for name in cur_set:
            last_seen_unique[name] = len(all_titles)

        step(
            f"第 {i+1} 屏:本屏 {len(cur_set)} 个名称,新增 {len(new_names)},"
            f"累计 {len(all_titles)},已标记重复 {len(duplicates)}"
        )

        if not new_names:
            stale_rounds += 1
            if stale_rounds == 1:
                time.sleep(2.5)  # 给瀑布流/分页懒加载留时间
            if stale_rounds >= 3:  # 连续三屏无新内容,认为已到底
                step("连续多屏无新内容,判定已到底,停止滚动")
                break
        else:
            stale_rounds = 0

        prev_screen = cur_set
        _swipe_up(app)
        time.sleep(2.2)

    step(f"采集完成:扫描 {screens_scanned} 屏,共 {len(all_titles)} 个不同短剧名称")
    print(f"[ranking-names] 扫描 {screens_scanned} 屏,采集到 {len(all_titles)} 个不同短剧名称")
    print(f"[ranking-names] 名称样例: {sorted(all_titles)[:20]}")

    # 至少要真正采集到名称,否则说明没真正测到 ranking tab
    assert all_titles, "ranking tab 未采集到任何短剧名称,无法判定重复性"

    dup_names = sorted(duplicates.keys())
    if dup_names:
        _shot(app, "ranking_names_99_found.png")
        step(f"❗检测到 {len(dup_names)} 个重复短剧名称:{dup_names}")
        print("=" * 60)
        print(f"[ranking-names] 重复的短剧名称({len(dup_names)} 个):")
        for name in dup_names:
            print(f"   - {name}  ← {'; '.join(duplicates[name])}")
        print("=" * 60)
    else:
        step("✅ 未检测到重复短剧名称")
        print("[ranking-names] 未检测到重复的短剧名称")

    # 结论不写死:断言真实反映界面。存在重复则失败,并在消息里给出重复清单。
    assert not dup_names, (
        f"首页 ranking tab 存在重复短剧名称({len(dup_names)} 个): {dup_names}"
    )
    step("✅ ranking tab 无重复短剧名称")
