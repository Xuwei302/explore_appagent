"""首页「ranking」tab 短剧名称重复检测 + 重复名称清单输出 —— 真机 Appium 测试。

需求:测试首页 ranking tab 下有没有重复的短剧名称,并把重复的短剧名称输出出来。

实现要点(复用 tests/test_ranking_duplicate_titles.py 的导航/采集逻辑):
- 复用 conftest 的 `app` 夹具拿到已连接会话;
- 先 `ensure_ranking_tab` 导航到「发现」tab -> 顶部「ranking」内容 tab;
- 短剧名称 resource-id 结尾为 `shorts_name_tv`,用 page_source(XML)采集,避免滚动 StaleObject;
- 边滚动边采集;为排除滚动重叠造成的「同一张卡被拍两次」误判,只在
  「同一屏内出现多次」或「滚出新内容后非相邻屏重现」时判定为真正重复;
- 在标准输出打印重复短剧名称清单(供程序/人读取);存在重复时断言失败(FAIL)。
"""
from __future__ import annotations

import time
from collections import Counter

from tests.test_ranking_duplicate_titles import (
    ensure_ranking_tab,
    _collect_titles_on_screen,
    _swipe_up,
    _shot,
)


def test_ranking_report_duplicate_drama_titles(app, step):
    """滚动浏览 ranking tab,采集全部短剧名称,输出重复清单并断言无重复。"""
    step("导航到首页 -> 顶部 ranking tab")
    assert ensure_ranking_tab(app), "无法导航到首页 ranking tab,或该 tab 未出现短剧卡片"
    _shot(app, "ranking_report_01_start.png")

    all_titles: set[str] = set()           # 全局见过的名称(去重)
    prev_screen: set[str] = set()          # 上一屏名称集合(排除相邻屏重叠)
    last_seen_unique: dict[str, int] = {}  # 名称 -> 最后一次出现时的全局唯一数快照
    duplicates: dict[str, list[str]] = {}  # 重复名称 -> 证据列表

    def _mark(name: str, evidence: str) -> None:
        duplicates.setdefault(name, []).append(evidence)

    max_scrolls = 20
    stale_rounds = 0
    screens_scanned = 0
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

        if not new_names:
            stale_rounds += 1
            if stale_rounds == 1:
                time.sleep(2.5)  # 给瀑布流/分页懒加载留时间
            if stale_rounds >= 3:  # 连续三屏无新内容,认为已到底
                break
        else:
            stale_rounds = 0

        prev_screen = cur_set
        _swipe_up(app)
        time.sleep(2.2)

    step(f"实际扫描 {screens_scanned} 屏,采集到 {len(all_titles)} 个不同短剧名称")
    print(f"[ranking-report] 扫描 {screens_scanned} 屏,采集到 {len(all_titles)} 个不同短剧名称")
    print(f"[ranking-report] 名称样例: {sorted(all_titles)[:20]}")

    # 至少要真正采集到名称,否则说明没真正测到 ranking tab
    assert all_titles, "ranking tab 未采集到任何短剧名称,无法判定重复性"

    dup_names = sorted(duplicates.keys())
    if dup_names:
        _shot(app, "ranking_report_99_found.png")
        step(f"检测到 {len(dup_names)} 个重复短剧名称")
        print("=" * 50)
        print(f"[ranking-report] 重复的短剧名称({len(dup_names)} 个):")
        for name in dup_names:
            print(f"   - {name}  ← {'; '.join(duplicates[name])}")
        print("=" * 50)
    else:
        step("未检测到重复短剧名称")
        print("[ranking-report] 未检测到重复的短剧名称")

    assert not dup_names, (
        f"首页 ranking tab 存在重复短剧名称({len(dup_names)} 个): {dup_names}"
    )
    step("✅ ranking tab 无重复短剧名称")
