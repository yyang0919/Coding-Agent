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

默认只修改 sandbox 的 `workdir`，不会直接改原项目。如果确认要写回原项目，可以使用：

```powershell
python -m minimascoder apply-run runs/run_xxx --yes
```

## 设计特点

- Orchestrator：普通 Python 状态机，控制流程、工具执行、重试和终止。
- PlannerAgent：根据任务和 repo map 生成计划。
- EngineerAgent：读取代码、搜索、使用 `apply_patch` 做局部修改，并请求运行验证命令。
- Runner：用 `shell=False` 和 allowlist 执行命令。
- Verifier：根据真实 returncode、非空 diff、测试保护和安全策略判断任务是否完成。
- ContextManager：使用 Working / Repo / Event Memory 构建 Context Packet，不直接把完整历史塞给模型。
