# explore_appagent —— 飞书驱动的分层 App 测试网关

在 Mac mini / 工作站常驻一个后台服务,通过**飞书长连接**监听消息。你在群里
@ 它说一句话,它就完成 app 内测试,并把**带截图和分步日志的 HTML 报告**推回飞书。

核心理念:**有现成脚本走现成脚本(快、确定);没有现成脚本,交给可替换的
AI Agent(默认 Kiro)临场写用例**。关键设计是——无论哪条路,最终都由系统统一用
pytest 跑、出同一种报告;Agent 只负责"写用例文件",不负责执行。Agent 这一层做了
抽象,**将来不用 Kiro 也能整套继续跑**。

## 能力速览

- **两级路由**:命中预定义任务走现成脚本(快路径);否则交给 Kiro 临场写用例。
- **Kiro 只写、系统统一跑**:Kiro 在 `tests/` 下新建一个 pytest 用例文件并回报
  `KIRO_TEST_FILE`,由系统的 `PytestRunner` 运行 —— 临场路与现成脚本路产出**同一种
  HTML 报告**(内嵌截图 + 分步日志)。
- **闭环自修正(给 Kiro 装"眼睛")**:用例在真机跑失败时,系统把**失败现场**(界面
  截图 + 元素坐标快照 + 去噪日志)回灌给 Kiro,让它用多模态能力**看图改错**再跑。
  带护栏:最多 N 轮 / 同错即停 / 无产出即止。
- **结构化判定**:不轻信退出码。Kiro 必须输出 `KIRO_TEST_VERDICT`(PASS/FAIL/BLOCKED)
  才算数;缺判定标记一律标记为"无法确认",绝不误报通过。
- **混合定位(无需专用视觉模型)**:Appium 同时提供 `page_source`(元素树)与截图,
  靠文本结构精准定位 + 视觉辅助判断,比纯像素坐标可靠。
- **数据库校验**:需求含"数据库/字段/SQL/表"等字样时,可用只读 `db` 夹具做 SQL 断言
  (SELECT/SHOW/DESC 白名单,拒绝写操作,多库按名字访问)。
- **三方支付(Stripe)**:`payment` 夹具提供 Stripe 测试卡,支持支付流程冒烟。
- **飞书回执**:文本回执 + 自包含 HTML 报告文件 + 截图消息;失败带现场。
- **随时停止**:群里发"停止/取消/stop",按 chat_id 杀掉该会话正在跑的子进程。
- **安全优先**:飞书白名单鉴权 + 受限 Kiro agent(`allowedPaths`/`allowedCommands`)+
  默认不放开全部工具;LLM 只翻译意图,绝不直接拼 shell。

## 分层架构

```
飞书消息 (@机器人)
   │  gateway/    飞书长连接 + 白名单鉴权 + 消息处理(含"停止"指令)
   ▼
nlu/         意图解析:一句话 -> 结构化 TaskRequest(关键词兜底 + 可选 LLM)
   ▼
scheduler/   二级路由分发器
   ├─ 命中预定义任务 ──→ runner/PytestRunner  跑现成脚本(快路径)
   └─ 无现成脚本 ──────→ scheduler/IterativeRunner
   │                        └─ agents/KiroAgent 写用例文件
   │                        └─ runner/PytestRunner 真机跑
   │                        └─ 失败? 收集现场 → 回灌 Kiro 看图改 → 再跑(闭环)
   ▼
report/      统一 TestResult -> 飞书可读报告(HTML 附件 + 截图 + 分步日志)
```

| 目录 | 职责 | 锁死风险 |
|------|------|----------|
| `agents/` | **可替换 Agent 抽象层**(防锁死核心)。`TestAgent` 接口 + `KiroAgent`(默认,已实现) + `MockAgent`(离线 demo) + `DroidrunAgent`(占位) + `factory` 切换开关 | 仅此层与 Kiro 耦合,换后端改一行配置 |
| `scheduler/` | 二级路由(`dispatcher`)+ 闭环自修正(`iterative`)+ 取消登记表(`cancel`) | 无 |
| `runner/` | Appium 驱动(`appium_driver`)+ Pytest 运行器(`pytest_runner`) | 无,开源标准 |
| `tasks/` | 预定义任务注册表(你审核过的稳定用例) | 无,纯标准 |
| `nlu/` | 自然语言意图解析(关键词兜底 + 可选 LLM 钩子) | 无 |
| `gateway/` | 飞书长连接客户端(`feishu_client`)+ 消息处理(`handler`) | 无,自有代码 |
| `report/` | 结果格式化成飞书回执(`formatter`) | 无 |
| `db/` | 测试库只读校验(`client`,SQLAlchemy 多库) | 无 |
| `config/` | 配置加载(飞书/agent/设备/支付/数据库) | 无 |
| `tests/` | pytest 用例 + `conftest.py`(app/step/db/payment 夹具 + 截图内嵌钩子) | 无 |
| `kiro_agents/` `.kiro/` | **受限 Kiro agent 安全配置** + 写用例的 steering 规范 | - |

## 防锁死设计

整个系统只有 `agents/factory.py` 知道当前用的是哪个后端。换掉 Kiro:
1. 在 `agents/` 下补全 `DroidrunAgent`(或你自建的 `XxxAgent`,实现 `TestAgent` 接口)。
2. 把 `config.yaml` 里 `agent.backend` 从 `kiro` 改成 `droidrun`。
3. 其余所有代码(网关、Appium、测试脚本)零改动;沉淀的用例库零损失。

## 闭环自修正是怎么工作的

无现成脚本时,`IterativeRunner` 驱动一个"写 → 跑 → 看图改 → 再跑"的循环:

1. **写**:`KiroAgent` 收到自然语言需求,按 `.kiro/steering/appium-testing.md` 规范在
   `tests/` 下新建一个 pytest 用例文件,复用 `app`/`step` 夹具,并输出一行
   `KIRO_TEST_FILE: tests/xxx.py`。（Kiro **只写文件,不跑测试、不执行 shell**。）
2. **跑**:`PytestRunner` 用子进程跑该文件,生成自包含 HTML 报告(截图 + 分步日志内嵌)。
3. **看图改**:失败时 `conftest.py` 的钩子把"失败现场"(截图 + `text_elements` 元素坐标
   快照 + 去噪日志)落盘到 `artifacts/_loop/`;系统把它作为 `Feedback` 回灌给 Kiro,
   让它**用 read 的 Image 模式打开截图看清界面**后修正同一个文件。
4. **护栏**:达到 `self_heal_max_iters` 次上限、或连续两轮同一个错、或 Kiro 没产出可用
   文件时,停止循环并如实汇报。

## 快速开始

```bash
# 1. 安装最小依赖(只跑 demo / 现成脚本路径)
pip install pytest pytest-html

# 2. 离线 demo:验证整条闭环(默认用 mock agent,无需飞书 / 真机 / kiro-cli)
python3 main.py demo
python3 main.py demo "帮我跑一下 demo 冒烟"     # 指定一句话
python3 main.py demo --real "帮我测充值页"       # 用真实后端(需 kiro-cli)跑 demo

# 3. 离线交互:自己输入消息
python3 main.py repl

# 4. 接真实飞书(需要 lark-oapi + 凭证 + 真机 Appium)
cp config/config.example.yaml config/config.yaml   # 填入 app_id/secret/白名单/设备
pip install -r requirements.txt
python3 main.py serve
```

> `main.py demo` 默认用 `mock` agent,避免真正递归调用 kiro-cli;想用真实后端跑 demo
> 加 `--real`。

### 本地直接跑某个用例(不经飞书)

```bash
python3 -m pytest tests/test_recharge_page.py -v
# conftest 会按 config.yaml 的 device 段连接真机;pytest.ini 已开启分步日志实时打印
```

### 常驻(macOS LaunchAgent)

```bash
cp launchd/com.bingeup.testagent.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.bingeup.testagent.plist
```

## 配置(`config/config.yaml`)

复制 `config/config.example.yaml` 为 `config.yaml` 后填真实值。**`config.yaml` 已被
`.gitignore` 忽略,不入库**;不提供它时系统以 demo 安全模式运行(mock 飞书 + 离线交互)。

| 段 | 关键字段 | 说明 |
|----|----------|------|
| `feishu` | `enabled` / `app_id` / `app_secret` / `allow_users` / `allow_chats` | 长连接凭证 + **白名单鉴权**(安全关键) |
| `agent` | `backend` / `kiro_bin` / `kiro_agent_config` / `trust_all_tools` / `trust_tools` / `timeout_s` / `self_heal_max_iters` | 后端选择、受限 agent、自修正轮数 |
| `device` | `platform` / `device_name` / `udid` / `app_package` / `app_activity` / `appium_server` / `no_reset` | 被测真机 + app |
| `payment` | `provider` / `email` / `card_*` | Stripe **测试卡**(仅测试模式有效,非真实银行卡) |
| `databases` | `name -> {type,host,port,user,password,database,description}` | 测试库只读校验,多库按名字访问 |

## 写用例的约定(给 Kiro,也给你自己)

规范见 `.kiro/steering/appium-testing.md`,参考范例 `tests/test_recharge_page.py`。要点:

- 用例放 `tests/`,文件名 `test_*.py`,函数名 `test_` 开头。
- **复用 `conftest.py` 的夹具**,不要自己写连接代码:
  - `app` —— 已连接的 Appium 会话(整轮复用同一会话,更稳更快)。常用方法:
    `find_texts()` / `tap_text()` / `page_source()` / `clickable_elements()` /
    `text_elements()` / `screenshot()` / `swipe_up()` / `current_activity()`。
  - `step("进入账号页")` —— 分步日志器,自动进控制台 + HTML 报告。
  - `db` —— 测试库只读查询(`db.query("库名", "SELECT ...")`),仅在涉及数据库校验时用。
  - `payment` —— Stripe 测试卡数据。
- 因 `no_reset=True`,用例开头先导航到已知起点。
- 用 `find_texts()/clickable_elements()/text_elements()/page_source()` 做**运行时动态断言**,
  不硬编码坐标 / 元素 id。
- Kiro 临场写、验证通过的新用例,沉淀后可在 `tasks/examples.py` 登记成一条 `TaskSpec`,
  下次同类请求自动走快路径。

## 安全(务必重视)

这个网关能在你机器上**写文件 + 跑命令**,因此:

- **飞书白名单**:`config.yaml` 的 `allow_users` / `allow_chats` 限制谁能触发。为空时,
  网关会在回执里附上你的 `open_id`/`chat_id`,方便回填后收紧。
- **受限 Kiro agent**:`kiro_agents/app-test-agent.json` 用 `allowedPaths` /
  `allowedCommands` 把 Kiro 锁在测试目录、测试命令内,即便被恶意指令也无法越权。
- **不默认放开全部工具**:`trust_all_tools` 默认 `false`。⚠️ **不要在 `trust_tools` 里放
  `shell`** —— 那会绕过 agent 配置的 `allowedCommands` 白名单;shell 命令的放行交给
  受限 agent 配置控制。
- **写跑分离**:Kiro 只写用例文件,真正的执行由系统的 `PytestRunner` 完成 —— LLM 绝不
  直接拼 shell。
- **数据库只读**:`db` 夹具默认只读,拒绝非查询语句,避免误改测试库。
- **凭证不入库**:`config/config.yaml` 在 `.gitignore` 中。切记不要把真实 `app_secret` /
  数据库密码提交进 git;联调中暴露过的密钥请到飞书开放平台 / 数据库侧轮换。

## 依赖

`requirements.txt` 已版本锁定,按需安装:

- **核心(demo / 现成脚本路径)**:`pytest`、`pytest-html`
- **配置文件**:`PyYAML`(不装则用内置默认配置)
- **真实飞书长连接(serve)**:`lark-oapi`
- **真机驱动**:`Appium-Python-Client`、`selenium`(另需本机装好 Appium Server + uiautomator2 驱动)
- **数据库校验**:`SQLAlchemy` + `PyMySQL`(Postgres 改用 `psycopg2-binary`)

## 报告与产物

- **HTML 报告**:`reports/<task>_<时间戳>.html`,自包含(截图 + 分步日志内嵌),作为飞书
  附件回传。
- **失败现场**:`artifacts/_loop/`(截图 + 元素快照 json),供闭环自修正回灌;每轮开始清空。
- 运行产物目录(`reports/`、`artifacts/`)已在 `.gitignore` 中。

## 现实预期

这套能自动化重复性的回归 / 冒烟 / 兼容性测试,但**不是 100% 替代人工**:
视觉/UI 自动化有可靠性上限,关键发布仍建议人工把关。它的定位是
"7×24 的回归执行助手",让你专注探索性测试与新功能验证。

## License

Internal
