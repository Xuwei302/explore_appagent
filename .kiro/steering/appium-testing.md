# Appium 测试编写规范（本项目）

当被要求为这个 Android app 写测试时，严格遵循以下约定。本规范在原有约定基础上，
吸收了业界端到端测试的质量原则（消除 flaky、动态断言、语义定位、可调试产物、
结构化判定），并全部改写成本项目的 **Appium + pytest + Python** 实现方式。

## 设备与 app
- 被测 app 包名/Activity/设备序列号都在 `config/config.yaml` 的 `device` 段。
- 真机已连接（`adb devices` 可见），Appium Server 跑在 `http://127.0.0.1:4723`。
- 如果 Appium Server 没起，先后台启动：`appium --base-path / &`。
- `no_reset=True`：真机不清数据，**用例开头必须先导航到已知起点**（见下）。

## 写用例的标准方式
- 新用例放在 `tests/` 目录，文件名 `test_*.py`，函数名 `test_` 开头。
- **直接复用 `tests/conftest.py` 的夹具**，不要自己手写连接/截图代码：
  - `app` —— 已连接的 `AppiumDriver` 会话（整轮复用同一会话，更稳更快）。
  - `step("进入账号页")` —— 分步日志器，自动进控制台 + HTML 报告。
  - `db` —— 测试库只读查询（`db.query("库名", "SELECT ...")`），仅涉及数据库校验时用。
  - `payment` —— Stripe 测试卡数据（仅 Stripe 测试模式有效）。
- `app`（`runner/appium_driver.py::AppiumDriver`）可用方法：
  - 读界面：`find_texts()`、`page_source()`、`clickable_elements()`、`text_elements()`、
    `current_activity()`、`window_size()`
  - 交互：`tap_text("充值", exact=True)`、`back()`、`swipe_up()`、`swipe_down()`
  - **条件等待（替代 sleep，见规则 1）**：`wait_for_text()`、`wait_until()`、
    `wait_for_activity_change()`、`tap_text_and_wait()`
  - 存证：`screenshot(path)`（一般无需手动调用，钩子会自动内嵌截图）

---

## 🚨 必须遵守的质量规则（Appium+pytest 版）

### 1. 禁止 `time.sleep()` 死等 —— 用条件等待
按秒死等是"带倒计时的 flaky"。移动端没有 network-idle 信号，但可以**轮询界面状态**。
- ❌ `app.tap_text("充值"); time.sleep(3); assert "充值中心" in app.find_texts()`
- ✅ 用封装好的条件等待：
  ```python
  # 点击并等待目标页文本出现（点击+等待合一）
  assert app.tap_text_and_wait("充值", "充值中心"), "点充值后未进入充值中心"

  # 等待跳转（Activity 变化）
  before = app.current_activity()
  app.tap_text("充值", exact=True)
  after = app.wait_for_activity_change(before)
  assert after != before, f"点充值后页面未跳转(仍在 {after})"

  # 等待任意条件成立
  assert app.wait_until(lambda: "我的钱包" in app.find_texts(), timeout_s=8), "未进入账号页"
  ```
- 唯一可接受的固定等待：**首帧加载的一次性短等待**（如冷启动后 `wait_for_text` 首个稳定文本），
  仍优先用 `wait_until` 轮询而非裸 `sleep`。

### 2. 用例自带状态、可独立重跑（幂等）
因 `no_reset=True` 且整轮复用同一会话，用例不能依赖"上一个用例把 app 停在某页"。
- 每个用例**开头先导航到已知起点**（参考 `ensure_account_page`：以"我的钱包"为锚点，
  带重试地回到账号页）。
- 不假设登录态/金币数等由别的用例留下；需要前置状态就自己导航/构造。
- 用例结束尽量 `app.back()` 回到中性页，减少对后续用例的影响（但不能依赖它）。

### 3. 像用户一样定位，不要爬 DOM / 硬编码坐标
- **首选文本/语义定位**：`find_texts()` 判断存在性、`tap_text()` 按文本点击。
- 需要布局/位置判断时用 `text_elements()` / `clickable_elements()` 的**运行时坐标**
  （注意：可点击卡片自身常无 text，文字在子 TextView，判断上下位置要用 `text_elements()`）。
- ❌ 不要硬编码像素坐标、元素 index、`resource-id` 链。这些一次改版就碎。
- ❌ 不要把说明性文字当按钮（如把"应用内购买""成功"提示误当可点击/成功信号）。

### 4. 断言反映真实界面，别写死结论
- 用 `find_texts()/text_elements()/clickable_elements()/page_source()` 做**动态断言**。
- 断言消息要带现场信息，便于失败排查：
  ```python
  assert "充值" in texts, f"未在账号页找到「充值」，实际文本: {texts[:30]}"
  ```

### 5. 失败必须可从产物调试（本项目已自动做到）
- `conftest.py` 钩子会在**每个用例结束**自动内嵌当前截图；失败时额外把
  截图 + 元素快照落盘到 `artifacts/_loop/`，供闭环自修正回灌。
- 因此**不要**在用例里写自己的一套截图/日志逻辑，交给夹具与钩子统一处理。
- 分步用 `step(...)` 记录"这一步在干什么"，让报告可读、失败可定位到步骤。

### 6. E2E 是金字塔顶，能低层验证的不要用真机验证
- UI 真机测试慢且有可靠性上限。只覆盖**真实风险路径**（付费墙、订阅、支付、核心浏览）。
- 纯数据正确性优先用 `db` 只读断言，不要为了查一个字段专门跑一长串 UI 操作。
- 视觉/文案的静态校验能用 `find_texts()` 一次快照完成的，不要拆成多次交互。

### 7. 数据库校验：只读、UI 与 DB 双向印证
- 仅当需求**明确涉及数据库/字段/SQL/表**时才用 `db` 夹具，且**只读**（拒绝写操作）。
- 支付/充值类用例，理想做法是**界面结果 + 数据库落单**双重断言：
  ```python
  # 例：下单后校验界面提示，并查库确认订单落库
  assert app.wait_for_text("支付成功", timeout_s=15), "界面未显示支付成功"
  rows = db.query("order_db", "SELECT status FROM orders ORDER BY id DESC LIMIT 1")
  assert rows and rows[0]["status"] == "paid", f"订单未落库或状态异常: {rows}"
  ```

### 8. 支付测试只用 Stripe 测试卡
- 支付流程一律用 `payment` 夹具里的 **Stripe 测试卡**，严禁真实银行卡/真实扣款。
- 只做"支付流程能走通/回执正确"的冒烟，不追求真实资金流。

---

## Appium flaky 根因速查表

| 症状 | 常见根因 | 正确修法（非绕过） |
|------|----------|--------------------|
| 点击后偶发断言失败 | 点完就断言，页面还没渲染完 | 用 `wait_for_text`/`wait_for_activity_change`，不要 `sleep` |
| `StaleElementReferenceException` | 动态页(视频/滚动)上逐元素取属性 | 用基于 `page_source` 单次快照的 `find_texts()/text_elements()` |
| 单独跑过、连跑挂 | 依赖上一个用例停留的页面 | 用例开头 `ensure_*` 导航到已知起点，做到幂等 |
| 找不到金色/图标按钮 | 按钮无 text，只按 text 找不到 | 用 `text_elements()`/`clickable_elements()` 按位置/邻近文本定位 |
| 会话创建偶发崩溃 | instrumentation 抖动 | driver.start 已内置重试；用例层不要自建会话 |
| 误报"支付成功" | 把页面提示语里的"成功"当结果 | 断言精确文本 + 数据库落单双重印证 |

## 参考范例
`tests/test_recharge_page.py` —— 演示 `ensure_account_page` 幂等导航 +
`find_texts()`/`clickable_elements()` 动态断言 + `step` 分步日志的完整写法。

## 运行
`python3 -m pytest tests/<你的用例>.py -v`

## 交付方式（必须）
你的职责是**写一个可被 pytest 收集运行的用例文件**（放在 `tests/`，文件名 `test_*.py`）。
**不要自己运行测试，也不要执行 adb/pytest 等任何 shell 命令**——运行与 HTML 报告由系统统一完成
（无头模式下这些命令会被安全策略拒绝）。

写完后在标准输出**单独输出一行**，告知系统你新建的用例文件：
```
KIRO_TEST_FILE: tests/<你新建的文件名>.py
```
要点复述：
- 复用 conftest 的 `app`/`step` 夹具，截图与分步日志会自动进报告；
- 用条件等待替代 `sleep`，用动态断言替代硬编码；
- 用例幂等：开头先导航到已知起点；
- 确保文件能被 pytest 正常收集（import 正确、函数名以 `test_` 开头）；
- 不要把结论写死，让断言真实反映界面。
