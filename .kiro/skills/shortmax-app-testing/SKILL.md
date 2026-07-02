---
name: shortmax-app-testing
description: 为短剧 App(com.startshorts.androidplayer)编写 Appium 自动化测试用例的领域知识与操作手册。当需要为这个 Android 短剧 app 写/改 pytest+Appium 用例(首页、剧集页、充值页、付费面板、订阅等)时使用。
---

# 短剧 App 测试知识库(com.startshorts.androidplayer)

为这个 Android 短剧 app 写 Appium 用例时,遵循以下经验,可显著提高首次写对的概率。

## 1. 页面(Activity)地图
- 首页/发现:`com.android.tv.storyreel.ui.activity.ReelHubActivity`
  - 底部导航 tab:发现、短剧、奖励、追剧、**我的**(account 页在「我的」)。
- 账号/我的:也在 `ReelHubActivity`,标志文本「我的钱包」。含「充值」按钮、金币/奖励币。
- 剧集/播放页:`com.android.tv.storyreel.ui.activity.theater.ReelTheaterActivity`(竖屏视频,上滑切下一集)。
- 充值页:`com.android.tv.storyreel.ui.activity.base.ReelFragmentContainer`,含周卡Pro/年卡Pro/金币套餐/价格。

## 2. 关键约束
- **no_reset=True**:app 状态跨用例保留。**用例开头必须先导航到已知起点**,不要假设停在某页。
- **剧集页是动态视频页**:界面元素一直在变。读取界面请用 `app.find_texts()`/`app.page_source()`
  (已基于单次快照实现,不会 stale)。不要自己缓存元素再延迟取属性。
- 你**只写用例文件、不运行**;不要执行 adb/pytest 等 shell 命令。

## 3. 可用夹具与方法(conftest + AppiumDriver)
- 夹具:`app`(已连接的 AppiumDriver)、`step`(分步日志,`step("...")`)。
- `app.find_texts() -> list[str]`:当前界面所有可见文本(判断"某文案/按钮在不在")。
- `app.clickable_elements() -> list[dict]`:可点击元素 + 坐标(x1,y1,x2,y2,cx,cy,cls,text),用于分析布局。
- `app.text_elements() -> list[dict]`:**所有带文本的节点 + 坐标**(判断"谁在上谁在下"用这个,不要用 clickable_elements 的 text)。
- `app.tap_text(text, exact=False) -> bool`:按文本点击。
- `app.swipe_up()` / `app.swipe_down()`:竖向滑动(剧集页切集 / 列表滚动)。
- `app.back()`、`app.current_activity()`、`app.window_size()`、`app.screenshot(path)`。

## 4. 常用导航配方
- 回账号页:循环——若 `find_texts()` 含「我的钱包」即到位;否则 `tap_text("我的", exact=True)` 或 `back()` 再试(参考 tests/test_recharge_page.py 的 ensure_account_page)。
- 进剧集页:首页点任意短剧卡片(可找 resource-id 含 shorts_name 的元素或可点击卡片),进入后 current_activity 应为 ReelTheaterActivity。
- 找付费/卡点集:在剧集页 `app.swipe_up()` 逐集前进,每次 `find_texts()` 检测付费面板特征。

## 5. 领域概念:付费面板「上订阅下内购」
短剧 app 的"卡点集"(锁定集)会弹付费面板,典型布局是**上方订阅、下方单集内购(金币解锁)**:
- **订阅(subscription)**特征文本:「周卡」「年卡」「月卡」「会员」「自动续费」「续费」「解锁所有」。
  (注意:面板上**不一定出现"订阅"二字**,实际显示的是「周卡Pro」「年卡Pro」「续费$X/周·自动续费」。)
- **内购(IAP/金币解锁)**特征文本:「金币」「奖励币」「应用内购买」,以及「价格: N金币」。
- 强信号(判定"确实到了付费面板"):同屏出现「价格:」/「应用内购买」/「自动解锁剧集」。

### ⚠️ 必读坑:可点击卡片自身没有文字
订阅/套餐卡片**可点击的是外层容器(ViewGroup/LinearLayout),text 为空**,文字在子 TextView 里。
所以**绝对不要**用 `clickable_elements()` 的 `text` 去匹配订阅/内购关键词(会全是空字符串,匹配到 0 个)。

### 正确做法:用 text_elements() 按坐标判断上下
```python
els = app.text_elements()          # 每个文本节点都带 cy 坐标(cy 越小越靠上)
SUB = ["周卡","年卡","月卡","会员","自动续费","续费","解锁所有"]
IAP = ["金币","奖励币","应用内购买"]
subs = [e for e in els if any(k in e["text"] for k in SUB)]
assert subs, "未识别到订阅类商品"
sub_top = min(e["cy"] for e in subs)
# 内购商品在订阅区之下:用 cy>=sub_top 过滤,自动排除顶部"价格:/余额:"余额头部(它在订阅之上)
iaps = [e for e in els if any(k in e["text"] for k in IAP) and e["cy"] >= sub_top]
assert iaps, "未识别到内购类商品"
sub_cy = sum(e["cy"] for e in subs) / len(subs)
iap_cy = sum(e["cy"] for e in iaps) / len(iaps)
assert sub_cy < iap_cy, "应为上订阅下内购"
```
要点:**用文本节点(text_elements)比较 cy;并用"在订阅区之下"(cy≥订阅最上沿)过滤内购,排除顶部余额头部。**

## 6. 卡点集付费 / 三方支付(Stripe)
付费面板底部布局(实测):并排的「G Pay」和金色「USD$ 5.99」按钮,**再下方一行**是说明文字「应用内购买」。

### 收银台(结账)页面 —— Stripe 卡支付的精确流程
点金色按钮后进入 H5 **收银台/结账**页面(标题「结账」,顶部有 StoryReel logo):
- **右上角(头像旁)显示 uid**(如 198634673,即 user_code,DB 校验要用,先记下)。
- 「**支付方式**」通常有三个,从上到下:
  1. **G Pay / Google Pay**(常默认选中)
  2. **信用卡或借记卡**(带 VISA/Mastercard 图标)← **这就是 Stripe 卡组支付**
  3. **PayPal**
- **走 Stripe 必须:先点选第二个「信用卡或借记卡」那一行(或其右侧单选圈),选中后才会出现/进入填卡信息**;不点选它直接找填卡框是找不到的。
- 选中后再用 `payment` 夹具的测试卡填卡(卡号/有效期/CVC/邮箱),提交完成支付。

```python
# 进入收银台后:
uid = _read_uid_top_right(app)          # 右上角 uid(user_code),记下,DB 校验最后才用
assert app.tap_text("信用卡或借记卡"), "未找到/未能点选 Stripe(信用卡或借记卡)支付方式"
time.sleep(2)                            # 等填卡区域出现
# 然后再用 payment 夹具填卡(payment.card_number / card_cvc / card_exp_month/year / email)
```

### ⚠️ 定位金色主按钮(USD$ X.XX)
- 金色 CTA 的文字是「USD$」+金额,而且**常被拆成两个文本节点**(`'USD$'`、`'5.99'`);它的可点击容器自身可能没文字。
- **绝不要**把「应用内购买」「价格:」「余额:」这些**说明性文字**当成按钮去点(它们点了没反应)。
- 正确定位:在 `text_elements()` 里找底部含 `USD$` 或 `$金额` 的节点,取其坐标,用 `app.driver.tap([(cx,cy)])` 点击;或找底部那一排里偏右、金额型的可点击区域。

### ⚠️ 成功判定要"强",不要被提示语骗
- 这个测试包可能显示「**当前为测试subscription模式,点击即可subscription成功**」「确定订阅」「掉单测试」等**说明/按钮文字**——里面的"成功"二字**不是**支付结果!
- **不要**用"成功"这种宽泛词判成功。用强信号:**卡点集已解锁可继续播放**、出现**订单/支付完成页**、或(若需求允许)**数据库 status=1**。
- 真机真实支付有不确定性:断言如实反映"界面是否真的解锁/下单",不要把提示文字当结果。

### Stripe 填卡(若确实进入 Stripe 表单)
```python
def test_xxx(app, step, payment):
    # payment.card_number / card_cvc / card_exp_month / card_exp_year / email
    # 仅当点金色按钮后真出现信用卡表单(EditText)时才填;没有表单说明该测试包是
    # "点击即订阅成功"模式,按实际流程点"确定订阅"等即可,不要强行找 Stripe 表单。
    ...
```
`4242 4242 4242 4242` 是 Stripe 官方测试卡,只在 Stripe 测试模式有效。

## 7. 数据库校验(仅当需求提到"数据库")
**规则:只有需求里出现"数据库"字样时才查库;否则完全不要碰数据库。**
需要校验时,用 `db` 夹具做**只读**查询(SELECT/SHOW...,写操作会被拒):
```python
def test_xxx(app, step, db):
    # 可用库见 config 的 databases 段;db.describe() 可列出库名+备注
    n = db.scalar("order_db", "SELECT COUNT(*) FROM recharge_order WHERE uid=:uid",
                  {"uid": 198634673})
    assert n and n > 0, "数据库中未查到该用户的充值订单"
    rows = db.query("user_db", "SELECT coin FROM wallet WHERE uid=:uid", {"uid": 198634673})
    step(f"DB 查到钱包: {rows}")
```
用 app 界面操作 + 数据库结果**双重校验**(如:充值后界面金币增加,且 DB 订单/余额同步)。

### 订阅校验专用流程(hi_subscription_user)——数据库是【最后一步】
**铁律:数据库校验永远放在最后。必须先把 app 业务流程完整跑完(选剧→卡点集→金色按钮→Stripe支付→支付完成),再查库验证结果,绝不在业务流程中途查库。**

正确顺序:
1. **跑完整 app 业务流程**:一路操作到**支付/订阅完成**。
2. (流程中)在 **H5 收银台页面右上角**会显示一个 uid(其实是 user_code),**先记下来**
   (`app.find_texts()`/`app.text_elements()` 取右上角那串),但**先不查库**。
3. **业务流程结束后(最后一步)**才做数据库校验,且分两步查:
   - `SELECT id FROM hi_user WHERE user_code = :uid`(uid=收银台取到的)
   - `SELECT * FROM hi_subscription_user WHERE user_id = :id`(id=上一步查到的)
4. 当前 StoryReel app 用 **`storyreel`** 库。结构示例:
```python
def test_xxx(app, step, db):
    # —— 先跑完整业务流程 ——
    step("1. 选剧 -> 进剧集页 -> 滑到卡点集")
    ...
    step("2. 点金色按钮 -> 进收银台")
    uid = _read_uid_top_right(app)         # 收银台右上角 uid,先记下,暂不查库
    step(f"收银台 uid(user_code) = {uid}")
    step("3. 用 Stripe 测试卡完成支付,等待支付/订阅完成")
    ...                                    # 走完支付,确认界面到达"完成/已解锁"
    # —— 业务流程跑完后,最后一步才查数据库 ——
    step("4.【最后一步】数据库校验 hi_subscription_user")
    real_id = db.scalar("storyreel", "SELECT id FROM hi_user WHERE user_code = :u", {"u": uid})
    assert real_id, f"hi_user 未查到 user_code={uid}"
    rows = db.query("storyreel",
                    "SELECT pay_amount, dollar, status FROM hi_subscription_user WHERE user_id = :id",
                    {"id": real_id})
    assert rows, "支付后未在 hi_subscription_user 查到订阅记录"
    assert rows[-1]["status"] == 1, f"status 期望1,实际 {rows[-1]['status']}"
```
注意:① 界面 uid 是 **user_code**,必须先经 hi_user 换成真实 id 再查 hi_subscription_user;
② 查库只用于**最终结果验证**,放在所有 app 操作之后。

## 8. 断言与稳健性
- 滑动后 `time.sleep(2~3)` 等待加载再读取。
- 找不到目标时,设上限(如最多 12 次上滑)后**干净地失败并说明**,不要死循环。
- 断言要反映真实界面,别把结论写死;失败信息带上 `find_texts()[:30]` 便于排查。

## 9. 参考范例
`tests/test_recharge_page.py` 展示了:导航到已知起点、点击跳转校验、底部按钮横向布局判断、分步日志的完整写法。新用例照此风格写。
