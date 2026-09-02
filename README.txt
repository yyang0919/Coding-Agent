**Git 仓库地址**
https://github.com/yyang0919/Coding-Agent.git

**运行方式**
- 本项目使用 Python 实现。
- 进入项目目录后，执行 python -m pip install -r requirements.txt 安装依赖。
- 在未入库的 .env 文件中配置 OPENAI_API_KEY、OPENAI_BASE_URL、OPENAI_MODEL。
- 命令行运行：python -m minimascoder run 任务内容 --repo 项目目录。
- 网页端运行：python -m minimascoder web，然后打开 http://127.0.0.1:8765。
- 运行结果保存在 runs 目录，包括 final_report.md、diff.patch 和 workdir。

**特色功能说明**
- **SOP 流水线协作**：系统以 Orchestrator 为主控，按意图判断、任务规划、代码修改、运行验证、结果总结的顺序推进。IntentAgent 判断意图，PlannerAgent 生成计划，EngineerAgent 读写文件并请求执行验证命令，Verifier 根据运行结果判断是否完成。验证失败时，JudgeAgent 辅助分析原因；最后 AnswerAgent 将修改内容和验证结论整理为回复。
- **沙箱执行**：每个 session 都在独立 workdir 沙箱中执行，系统不会直接修改用户原代码。每轮完成后，网页端先展示 diff、修改报告和验证结果。用户不满意时，可以在同一会话继续追问或要求修改。确认正确后，只需点击应用修改，或用 apply-run、apply-session 写回原项目。
- **上下文管理**：系统按角色构造 Context Packet。不同 agent 会接收与自身职责最相关的信息，从而减少无关内容干扰。
- **分层记忆**：短期记忆保存当前任务状态、最近对话和执行事件。长期记忆保存成功经验，帮助后续任务复用有效策略。
- **安全控制**：工具执行加入路径保护、风险分级和超时控制。
