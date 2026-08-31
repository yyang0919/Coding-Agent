# MiniMAS Coder

MiniMAS Coder 是一个从零实现的轻量级多角色 coding agent。它不使用 LangChain、LangGraph、AutoGen、CrewAI 等 agent 框架，而是自己实现 Orchestrator、工具系统、上下文管理、命令执行、错误处理和验证闭环。

## 运行方式

先安装依赖：

```powershell
python -m pip install -r requirements.txt
```

设置环境变量：

```powershell
$env:OPENAI_API_KEY="你的 API key"
$env:OPENAI_BASE_URL="https://api.openai.com/v1"
$env:OPENAI_MODEL="gpt-4o-mini"
```

运行演示任务：

```powershell
python -m minimascoder run "请为 examples/todo_app 添加 search_tasks(keyword) 功能，要求支持大小写不敏感搜索；补充 pytest 测试，并运行测试直到全部通过。" --repo examples/todo_app
```

进入多轮会话模式：

```powershell
python -m minimascoder chat --repo examples/todo_app
```

查看和恢复历史会话：

```powershell
python -m minimascoder sessions
python -m minimascoder chat --session sessions/session_xxx
```

多轮会话会保存在 `sessions/` 目录下。每个 session 都有独立的 `workdir`，相当于一个独立沙箱；后续对话会继续在这个沙箱中工作，不会直接修改原项目，也不会影响其他会话。

命令执行采用风险分级：测试、编译、运行本地程序等低风险命令会自动执行；安装依赖、构建工具、未知命令等中风险命令需要加 `--allow-medium-commands`；删除、路径逃逸等高风险命令默认拒绝，只能用 `--dangerously-allow-high-risk-commands` 临时开启。

运行结束后查看：

```text
runs/run_xxx/final_report.md
runs/run_xxx/diff.patch
runs/run_xxx/workdir/
```

启动本地网页控制台：

```powershell
python -m minimascoder web
```

然后在浏览器打开：

```text
http://127.0.0.1:8765
```

网页端可以输入任务、选择项目目录、启动 Agent、查看执行时间线、报告、diff、日志、workdir 文件，并在确认后把修改应用回原项目。

如果 `llm-smoke` 成功，但真正运行任务时报 `WinError 10013`，请先运行真实任务级检查：

```powershell
python -m minimascoder llm-task-smoke --repo examples/todo_app
```

如果这个命令成功，说明模型接口本身没问题，请关闭旧网页服务并从当前 PowerShell 重新启动 `python -m minimascoder web`。网页服务启动时会打印 `PID` 和 `Python` 路径，便于确认浏览器连接的是新进程。

如果这个命令也失败，说明较大的真实任务 prompt 在当前网络环境下被防火墙、代理/VPN 或安全软件拦截，需要允许当前 `python.exe` 访问网络，或换用可访问该模型网关的网络环境。

C++ 任务需要本机安装编译器。如果报告里出现：

```text
g++ ... FileNotFoundError: [WinError 2]
clang++ ... FileNotFoundError: [WinError 2]
```

说明当前系统找不到 C++ 编译器。可以安装 MinGW-w64 或 MSYS2，并把 `g++` 加入 PATH；安装后运行 `python -m minimascoder doctor`，看到 `CXX=OK(...)` 才能完成 C++ 编译验证。纯 C++ 算法题不应该用 `pytest` 验证，`pytest returncode=5` 通常表示当前目录没有 Python 测试可运行。

默认只修改 sandbox 的 `workdir`，不会直接改原项目。如果确认要写回原项目，可以使用：

```powershell
python -m minimascoder apply-run runs/run_xxx --yes
python -m minimascoder apply-session sessions/session_xxx --yes
```

## 设计特点

- Orchestrator：普通 Python 状态机，控制流程、工具执行、重试和终止。
- PlannerAgent：根据任务和 repo map 生成计划。
- EngineerAgent：读取代码、搜索、使用 `apply_patch` 做局部修改，并请求运行验证命令。
- IntentAgent：在多轮会话中调用 LLM 判断用户意图，区分改代码、提问、验证、状态查询和应用修改。
- JudgeAgent：当规则 Verifier 失败时，调用 LLM 判断失败更像代码错误、测试错误、环境缺失还是证据不足，但不会单独决定任务成功。
- SessionManager：保存历史会话，为每个会话维护独立 sandbox/workdir，并管理 turn、对话记录和累计 diff。
- Runner：用 `shell=False` 和 allowlist 执行命令。
- Verifier：根据真实 returncode、非空 diff、测试保护和安全策略判断任务是否完成。
- ContextManager：使用 Working / Repo / Event Memory 构建 Context Packet，不直接把完整历史塞给模型。
