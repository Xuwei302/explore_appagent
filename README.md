# explore_appagent —— 飞书驱动的分层 App 测试网关

在 Mac mini / 工作站常驻一个后台服务,通过**飞书长连接**监听消息。你在群里
@ 它说一句话,它就完成 app 内测试并把报告推回飞书。

核心理念:**有现成脚本走现成脚本(快、确定);没有现成脚本,交给可替换的
AI Agent(默认 Kiro)临场写代码 + 跑测试**。Agent 这一层做了抽象,**将来不用
Kiro 也能整套继续跑**。

## 分层架构

```
飞书消息 (@机器人)
   │  gateway/  飞书长连接 + 白名单鉴权 + 消息处理
   ▼
nlu/        意图解析:一句话 -> 结构化 TaskRequest
   ▼
scheduler/  二级路由分发器
   ├─ 命中预定义任务 ─→ runner/  Pytest 跑现成脚本(快路径)
   └─ 无现成脚本 ─────→ agents/  TestAgent(默认 KiroAgent)临场写+跑
   ▼
report/     统一 TestResult -> 飞书可读报告(失败带日志/截图)
```

| 目录 | 职责 | 锁死风险 |
|------|------|----------|
| `agents/` | **可替换 Agent 抽象层**(防锁死核心)。`TestAgent` 接口 + `KiroAgent` 默认实现 + `DroidrunAgent` 占位 + `factory` 切换开关 | 仅此层与 Kiro 耦合,换后端改一行配置 |
| `tasks/` | 预定义任务注册表(你审核过的稳定用例) | 无,纯标准 |
| `runner/` | Appium 驱动 + Pytest 运行器 | 无,开源标准 |
| `nlu/` | 自然语言意图解析(关键词兜底 + 可选 LLM) | 无 |
| `scheduler/` | 二级路由:有脚本 / 无脚本 | 无 |
| `gateway/` | 飞书长连接客户端 + 消息处理 | 无,自有代码 |
| `report/` | 结果格式化 | 无 |
| `config/` | 配置加载 | 无 |
| `kiro_agents/` | **受限 Kiro agent 安全配置** | - |

## 防锁死设计

整个系统只有 `agents/factory.py` 知道当前用的是哪个后端。换掉 Kiro:
1. 在 `agents/` 下补全 `DroidrunAgent`(或你自建的 `XxxAgent`)。
2. 把 `config.yaml` 里 `agent.backend` 从 `kiro` 改成 `droidrun`。
3. 其余所有代码(网关、Appium、测试脚本)零改动;沉淀的用例库零损失。

## 安全(务必重视)

这个网关能在你机器上**拉代码 + 执行命令**,因此:
- **飞书白名单**:`config.yaml` 的 `allow_users` / `allow_chats` 限制谁能触发。
- **受限 Kiro agent**:`kiro_agents/app-test-agent.json` 用 `allowedPaths` /
  `allowedCommands` 把 Kiro 锁在测试目录、测试命令内,即便被恶意指令也无法越权。
- **不默认放开全部工具**:`trust_all_tools` 默认 `false`,只放开必要工具。
- LLM 只"翻译意图",**绝不直接拼 shell** —— 实际执行的永远是审核过的代码或受限 agent。

## 快速开始

```bash
# 1. 安装最小依赖(只跑 demo / 现成脚本路径)
pip install pytest

# 2. 离线 demo:验证整条闭环(无需飞书 / 真机)
python3 main.py demo

# 3. 离线交互:自己输入消息
python3 main.py repl

# 4. 接真实飞书(需要 lark-oapi + 凭证)
cp config/config.example.yaml config/config.yaml   # 填入 app_id/secret/白名单
pip install -r requirements.txt
python3 main.py serve
```

### 常驻(macOS LaunchAgent)

```bash
cp launchd/com.bingeup.testagent.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.bingeup.testagent.plist
```

## 接入真实能力的待办(骨架已留好钩子)

- `gateway/feishu_client.py::FeishuClient` —— 填充 lark-oapi 长连接收发(docstring 有范例)。
- `runner/appium_driver.py::AppiumDriver` —— 填充 Appium 会话 / 截图 / page_source。
- `nlu/parser.py::IntentParser` —— 接你选的 LLM 做更鲁棒的意图解析。
- `agents/droidrun_agent.py` —— 需要换后端时再实现。

## 现实预期

这套能自动化重复性的回归 / 冒烟 / 兼容性测试,但**不是 100% 替代人工**:
视觉/UI 自动化有可靠性上限,关键发布仍建议人工把关。它的定位是
"7×24 的回归执行助手",让你专注探索性测试与新功能验证。
