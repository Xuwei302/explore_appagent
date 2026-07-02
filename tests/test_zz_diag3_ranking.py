"""诊断:对比 swipe vs UiScrollable.flingForward,看哪种能稳定滚出瀑布流。跑完即删。"""
from __future__ import annotations

import time

from appium.webdriver.common.appiumby import AppiumBy

from tests.test_ranking_duplicate_titles import (
    ensure_ranking_tab,
    _collect_titles_on_screen,
)


def _fling(app):
    w, h = app.window_size()
    try:
        app.driver.execute_script("mobile: scrollGesture", {
            "left": int(w * 0.1), "top": int(h * 0.2),
            "width": int(w * 0.8), "height": int(h * 0.6),
            "direction": "down", "percent": 1.0,
        })
        return True
    except Exception as e:
        print("FLING_ERR:", type(e).__name__, str(e)[:120])
        return False


def test_diag(app):
    assert ensure_ranking_tab(app), "导航失败"
    seen = set()
    for i in range(12):
        cur = set(_collect_titles_on_screen(app))
        new = cur - seen
        seen |= cur
        print(f"FLING screen {i+1}: total_unique={len(seen)} new={len(new)} cur_cnt={len(cur)}")
        ok = _fling(app)
        if not ok:
            print("no scrollable; break")
            break
        time.sleep(2.5)
    print("FLING_TOTAL_UNIQUE:", len(seen))
