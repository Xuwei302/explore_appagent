# Appium 测试编写规范(本项目)

当被要求为这个 Android app 写测试时,严格遵循以下约定。

## 设备与 app
- 被测 app 包名/Activity/设备序列号都在 `config/config.yaml` 的 `device` 段。
- 真机已连接(`adb devices` 可见),Appium Server 跑在 `http://127.0.0.1:4723`。
- 如果 Appium Server 没起,先后台启动:`appium --base-path / &`。

## 写用例的标准方式
- 新用例放在 `tests/` 目录,文件名 `test_*.py`。
- **直接复用 `tests/conftest.py` 的 `app` 夹具**拿到已连接的 Appium 会话,不要自己手写连接代码。
- `app` 是 `runner/appium_driver.py::AppiumDriver` 实例,可用方法:
  - `app.find_texts()` -> 当前界面所有可见文本(list[str]),适合判断"某按钮/文案在不在"。
  - `app.tap_text("充值")` -> 按文本点击,返回是否成功。
  - `app.page_source()` -> 界面元素树 XML(精准定位用)。
  - `app.screenshot(path)` -> 截图。
  - `app.current_activity()`、`app.window_size()`。
- 断言失败前,先 `app.screenshot("artifacts/<名字>.png")` 存证。

## 参考范例
看 `tests/test_recharge_page.py` —— 它演示了用 `app` 夹具 + `find_texts()` 做断言的完整写法。

## 运行
`python3 -m pytest tests/<你的用例>.py -v`

## 交付方式(必须)
你的职责是**写一个可被 pytest 收集运行的用例文件**(放在 tests/,文件名 test_*.py)。
**不要自己运行测试,也不要执行 adb/pytest 等任何 shell 命令**——运行与 HTML 报告由系统统一完成
(无头模式下这些命令会被安全策略拒绝)。

最后在标准输出单独输出一行,告知系统你新建的用例文件:
```
KIRO_TEST_FILE: tests/<你新建的文件名>.py
```
要点:
- 务必复用 conftest 的 `app`、`step` 夹具,这样截图与分步日志会自动进报告;
- 用 find_texts()/clickable_elements()/page_source() 做**运行时动态断言**,
  无需预先用 adb 探查屏幕,也无需硬编码坐标/元素 id;
- 确保文件能被 pytest 正常收集(import 正确、函数名以 test_ 开头);
- 不要把结论写死,让断言真实反映界面。
