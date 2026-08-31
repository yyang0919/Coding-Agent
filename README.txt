Git 仓库地址：待填写。

运行方式：先执行 `python -m pip install -r requirements.txt`，再在 `.env` 中配置 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。可用 `python -m minimascoder doctor` 检查环境，用 `python -m minimascoder llm-smoke` 测试模型接口。

命令行运行示例：
`python -m minimascoder run "请为 examples/todo_app 添加 search_tasks(keyword) 功能，补充 pytest 测试，并运行测试直到通过。" --repo examples/todo_app`

网页端运行方式：
`python -m minimascoder web`
然后打开 `http://127.0.0.1:8765`。网页端支持输入任务、选择项目目录、启动 Agent、查看执行时间线、报告、diff、命令结果、workdir 文件，并可在确认后把修改应用回原项目。

多轮会话：可用 `python -m minimascoder chat --repo examples/todo_app` 创建会话，用 `python -m minimascoder sessions` 查看历史会话，用 `python -m minimascoder chat --session sessions/session_xxx` 恢复继续。每个 session 都有独立 workdir，便于隔离不同任务。

项目说明：MiniMAS Coder 是一个从零实现的轻量级 coding agent，没有使用 LangChain、LlamaIndex、OpenAI Agents SDK、AutoGen、CrewAI 等 agent 框架。系统由 Orchestrator 调度 PlannerAgent、EngineerAgent、Runner、Verifier 和 Reporter，通过本地工具完成读写文件、搜索代码、应用补丁、执行命令、失败返工和生成报告。

特色功能：默认在 sandbox 的 workdir 中修改，保护原项目；使用 repo map、文件窗口、事件日志和工作记忆进行上下文管理；命令执行使用 allowlist、timeout 和 shell=False；Verifier 根据真实命令返回码、非空 diff、测试策略和安全规则判断任务是否完成；每次运行都会保存 events.jsonl、tool_calls.jsonl、verification.json、diff.patch 和 final_report.md，方便复盘和答辩展示。
