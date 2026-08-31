# MiniMAS Coder 多轮交互升级方案

这份文档说明如何把当前 MiniMAS Coder 从“一次性任务型 coding agent”升级为“多轮会话型 coding agent”。本方案先只描述设计和实现方法，不直接修改代码。确认方案后，再按这个文档逐步实现。

## 1. 现在的问题是什么

当前 MiniMAS Coder 的运行方式是：

```text
用户输入一个任务
  -> 创建一个 run
  -> 创建一个 sandbox/workdir
  -> agent 完成任务
  -> 生成报告
  -> 结束
```

这已经能完成单个编程任务，但它有一个明显不足：**每次任务都是孤立的**。

例如第一轮用户说：

```text
请给 todo_app 添加 search_tasks(keyword) 功能
```

agent 完成后，用户接着想说：

```text
很好，再让它支持正则搜索
```

现在的系统并不能自然理解“它”指的是上一轮添加的 `search_tasks(keyword)`。用户只能重新开一个新任务，并把上下文重新描述一遍。这就不像真实 coding agent，更像一次性命令工具。

真实 coding agent 应该支持：

```text
用户：先添加搜索功能
Agent：完成，测试通过
用户：再让它支持正则
Agent：基于上一轮结果继续修改
用户：解释一下刚才为什么这样写
Agent：基于当前代码和历史修改回答
用户：再运行一遍测试
Agent：在当前会话 workdir 中继续验证
```

因此，需要引入一个新的层：**Session 会话层**。

## 2. 升级后的目标

升级后系统应该同时支持两种模式。

第一种是现在已有的单次运行模式：

```powershell
python -m minimascoder run "任务" --repo examples/todo_app
```

它适合一次性任务、自动化脚本和快速演示。

第二种是新增的多轮会话模式：

```powershell
python -m minimascoder chat --repo examples/todo_app
```

或在网页端创建一个 session，然后连续输入多轮消息。

多轮会话模式的特点是：

1. 每个 session 都有自己独立的 `workdir`，相当于一个独立沙箱。
2. 同一个 session 内部共享一个持续存在的 `workdir`。
3. 不同 session 之间互相隔离，互不影响。
4. 每轮用户输入都会被保存成一个 turn。
5. 后续 turn 可以基于前面 turn 的修改继续工作。
6. 用户可以提问，不一定每轮都要改代码。
7. 用户可以要求继续修改、运行测试、查看状态、应用修改。
8. 最后可以把某个 session 的累计修改写回原项目。

一句话概括：

```text
run 模式：一次任务，一个 workdir，一次报告
session 模式：多轮对话，一个独立且持续的 workdir，多次 turn 报告，一个累计 diff
```

## 3. 新增核心概念：Session 和 Turn

### 3.1 Session 是什么

Session 表示一次连续的开发会话。

可以创建目录：

```text
sessions/session_20260830_153000/
```

里面保存：

```text
session.json
workdir/
conversation.jsonl
working_memory.json
repo_map.json
session_diff.patch
session_report.md
turns/
```

其中最重要的是 `workdir/`。它是这个会话的持续工作区。

第一轮开始时，系统把原项目复制到：

```text
sessions/session_xxx/workdir
```

之后每一轮修改都继续发生在这个 `workdir` 中，不再重新复制项目。

### 3.2 Turn 是什么

Turn 表示 session 里的一轮用户输入和 agent 响应。

例如：

```text
turn_001：添加 search_tasks(keyword)
turn_002：让 search_tasks 支持正则
turn_003：解释当前实现
turn_004：运行测试
```

目录可以设计为：

```text
sessions/session_xxx/turns/turn_001/
  input.txt
  intent.json
  plan.json
  events.jsonl
  tool_calls.jsonl
  command_results.jsonl
  turn_diff.patch
  final_report.md
```

这样每轮都能单独复盘。

### 3.3 为什么要区分 Session 和 Turn

如果只有 run，没有 session，系统不知道上一轮做了什么。

如果只有 session，没有 turn，所有日志混在一起，用户很难知道“这次输入导致了哪些修改”。

所以合理结构是：

```text
Session 保存长期上下文和累计 workdir
Turn 保存本轮输入、动作、验证和本轮 diff
```

这也更接近真实开发：一个开发分支里可能有多次提交，每次提交对应一次具体修改。

### 3.4 历史会话与独立沙箱

多轮交互不能只保存“当前这一轮对话”，还应该把历史会话完整保存下来。

原因很简单：真实使用 coding agent 时，用户可能同时处理多个不同任务。例如：

```text
会话 A：给 todo_app 添加搜索功能
会话 B：重构 C++ 输入输出逻辑
会话 C：让 README 更适合项目提交
```

如果这些任务都混在同一个工作区里，agent 很容易把上下文搞乱，用户也很难判断某一次修改到底属于哪个任务。因此更合理的设计是：

```text
一个 session = 一个独立开发现场 = 一个独立沙箱 workdir
```

目录可以设计成：

```text
sessions/
  session_20260830_101500/
    session.json
    workdir/
    conversation.jsonl
    working_memory.json
    session_diff.patch
    turns/

  session_20260830_143000/
    session.json
    workdir/
    conversation.jsonl
    working_memory.json
    session_diff.patch
    turns/
```

每个 `session_xxx/workdir` 都是从原项目复制出来的一份独立副本。agent 只能在这个会话自己的 `workdir` 中读写文件和执行命令，不直接修改原项目，也不会修改其他会话的 `workdir`。

这样做有三个好处。

第一，**上下文更清楚**。用户打开历史会话 A，agent 就只读取会话 A 的对话、记忆、代码状态和 diff；打开历史会话 B，就读取会话 B 的内容。

第二，**修改更安全**。不同任务的修改天然隔离。即使会话 A 的改动还没确认，也不影响会话 B 继续实验。

第三，**方便恢复和继续交互**。用户关闭程序后，下次可以从 session 列表里选择一个历史会话继续说：“继续刚才那个功能”“解释上一轮为什么这样改”“把测试再跑一遍”。

所以，升级后的系统不只是“支持多轮输入”，而是要支持“可恢复的多轮开发会话”。这是 coding agent 从命令工具走向真实开发助手的关键一步。

## 4. 新增 IntentAgent：用 LLM 判断用户本轮意图

多轮会话中，用户输入不一定都是“请修改代码”。它可能是：

```text
解释一下刚才为什么这么写
继续运行测试
把它改成支持正则
现在有哪些文件被修改了
把结果应用回原项目
退出
```

如果只靠关键词规则，很容易误判。

例如：

```text
你先别改，告诉我如果要支持正则应该改哪里
```

这句话包含“改”和“支持正则”，但用户实际意图是提问，不是让 agent 修改文件。

再比如：

```text
那就把它改成支持正则吧
```

如果只看当前句子，“它”指代不清楚；但结合上一轮会话，就知道它指的是 `search_tasks(keyword)`。

因此应该新增一个轻量 LLM 角色：

```text
IntentAgent
```

它专门负责判断用户这一轮输入是什么意图。

## 5. IntentAgent 的输入

IntentAgent 不应该只看当前一句话，而应该看一个小的意图上下文。

输入可以包括：

```json
{
  "current_user_input": "那就把它改成支持正则吧",
  "conversation_summary": "上一轮已在 TodoList 中添加 search_tasks(keyword)，当前实现是普通子串匹配，并已通过 pytest。",
  "recent_turns": [
    {
      "user": "请添加 search_tasks(keyword)",
      "agent": "已修改 todo.py 和 test_todo.py，pytest 通过"
    }
  ],
  "changed_files": ["todo.py", "test_todo.py"],
  "verification_status": "passed",
  "has_unapplied_changes": true
}
```

这些信息足够模型理解上下文，又不会太长。

## 6. IntentAgent 的输出

IntentAgent 必须输出 JSON：

```json
{
  "intent": "coding_task",
  "confidence": 0.93,
  "normalized_task": "在当前 TodoList.search_tasks(keyword) 功能基础上，增加正则表达式搜索支持，并补充或更新 pytest 测试。",
  "reason": "用户说“把它改成支持正则”，结合上一轮可知“它”指 search_tasks(keyword)。"
}
```

字段含义：

```text
intent           本轮意图类型
confidence       置信度
normalized_task  把上下文依赖表达改写成完整任务
reason           简短解释，方便日志和答辩
```

其中最重要的是 `normalized_task`。

多轮对话里，用户经常说：

```text
继续
把它改一下
再补两个测试
用刚才那个方案
```

这些话不能直接交给 PlannerAgent，否则 Planner 不知道“它”“刚才那个方案”指什么。

IntentAgent 的作用就是把它们改写成完整、明确、可执行的任务。

## 7. 意图类型设计

建议支持以下意图：

```text
coding_task
question
verification
status_request
apply_request
exit
```

### 7.1 coding_task

表示用户希望 agent 修改代码、添加功能、修 bug、补测试。

例子：

```text
给 todo_app 添加搜索功能
把它改成支持正则
修复刚才测试失败的问题
再补两个边界测试
```

处理方式：

```text
把 normalized_task 交给 Orchestrator 执行一轮 turn
```

### 7.2 question

表示用户只是想问问题，不希望修改代码。

例子：

```text
解释一下你刚才为什么这样写
这个 diff 有风险吗
如果要支持正则应该改哪里
```

处理方式：

```text
构造 chat context，调用 LLM 回答，不执行写工具和命令
```

### 7.3 verification

表示用户只想验证当前状态。

例子：

```text
再运行一遍测试
帮我编译一下
检查当前代码是否通过
```

处理方式：

```text
根据最近 plan 或项目类型运行验证命令
保存 command_results 和报告
```

### 7.4 status_request

表示用户想查看当前会话状态。

例子：

```text
现在改了哪些文件
当前 diff 是什么
上一次为什么失败
```

处理方式：

```text
直接从 session metadata、events、diff 中总结，不修改文件
```

### 7.5 apply_request

表示用户想把 session workdir 的累计修改写回原项目。

例子：

```text
把修改应用回原项目
保存这次修改
确认写回
```

处理方式：

```text
执行 apply-session
```

### 7.6 exit

表示退出会话。

例子：

```text
退出
exit
/exit
```

处理方式：

```text
保存 session 状态，结束交互
```

## 8. 为什么不能只靠规则判断意图

规则可以作为兜底，但不应该作为主逻辑。

因为用户语言有很多复杂情况：

### 8.1 否定表达

```text
你先别改，告诉我怎么改
```

规则看到“改”可能判断为 coding_task，但真实意图是 question。

### 8.2 上下文指代

```text
那就把它改成正则吧
```

规则不知道“它”是什么，LLM 可以结合会话摘要理解。

### 8.3 委婉请求

```text
这里是不是也应该补两个测试？
```

看起来像问题，但用户可能是在要求修改。

### 8.4 复合意图

```text
解释一下刚才失败原因，然后修复它
```

这句话同时包含 question 和 coding_task。IntentAgent 可以把它识别为 coding_task，并在 normalized_task 里保留“先解释再修复”的要求。

因此建议：

```text
优先使用 LLM 判断意图
LLM 失败时再使用简单规则 fallback
```

## 9. SessionManager 的职责

新增模块：

```text
minimascoder/session.py
```

它负责管理多轮会话。

主要职责：

```text
创建 session
加载 session
列出历史 session
恢复历史 session
创建 turn
保存 conversation.jsonl
调用 IntentAgent
根据 intent 分发处理逻辑
维护持续 workdir
保证不同 session 的 workdir 互相隔离
生成 turn diff 和 session diff
应用 session 修改到原项目
```

它位于 CLI/Web 和 Orchestrator 之间。

更具体地说，SessionManager 应该把“会话管理”和“代码执行”分开：

```text
SessionManager 负责：
  这个用户当前在哪个 session 里
  这个 session 的 workdir 在哪里
  这一轮是第几个 turn
  本轮意图是什么
  本轮结果应该保存到哪个目录

Orchestrator 负责：
  在指定 workdir 中完成一次具体 coding task
  调用 Planner、Engineer、Verifier
  生成本轮报告和日志
```

这样设计的好处是，原来的 Orchestrator 不需要理解“历史会话列表”这种产品层逻辑，它只要专心完成一次开发任务。SessionManager 则负责把多轮对话组织起来。

升级后的结构是：

```text
CLI / Web
  |
  v
SessionManager
  |
  +-- IntentAgent
  +-- AnswerAgent
  +-- Orchestrator.run_turn()
  +-- Runner/Verifier
```

单次 run 模式仍然可以直接走：

```text
CLI -> Orchestrator
```

多轮会话模式走：

```text
CLI/Web -> SessionManager -> Orchestrator
```

这样既不破坏现有功能，又能扩展多轮交互。

SessionManager 还应该提供一个 `list_sessions()` 能力，用来扫描 `sessions/` 目录，读取每个 `session.json`，返回历史会话列表。网页端左侧列表和 CLI 的历史会话命令都可以复用这个能力。

## 10. Orchestrator 需要怎么改

当前 Orchestrator 每次运行都会：

```text
创建 run_dir
复制 source_repo 到 workdir
执行任务
生成报告
```

多轮会话中，不能每轮都重新复制原项目，否则上一轮修改就丢了。

所以需要把 Orchestrator 改成支持两种用法。

### 10.1 单次 run

保持原样：

```python
run(task, repo)
```

内部自动创建：

```text
runs/run_xxx/workdir
```

### 10.2 session turn

新增可选参数：

```python
run(
    task,
    repo,
    run_dir=None,
    workdir=None,
    copy_repo=True
)
```

如果 `workdir` 已经存在，并且 `copy_repo=False`，Orchestrator 就直接在这个持续 workdir 上工作。

也就是说：

```text
第一次 session 创建时复制 repo
后续每个 turn 复用 session/workdir
```

### 10.3 为什么这样改

这样改的好处是：

1. 不推翻现有 Orchestrator。
2. run 模式继续可用。
3. session 模式可以复用同一套 Planner/Engineer/Verifier。
4. 多轮能力作为外层增强，而不是把核心逻辑改乱。

## 11. ContextManager 需要怎么改

多轮模式下，Engineer 需要知道前几轮发生了什么。

因此 Context Packet 应该增加：

```text
session_summary
recent_turns
current_session_diff_summary
user_preferences
```

例如第二轮用户说：

```text
把它改成支持正则
```

Engineer 看到的上下文应该包含：

```text
session_summary:
上一轮已为 TodoList 添加 search_tasks(keyword)，当前实现为大小写不敏感子串搜索。

recent_turns:
turn_001 用户要求添加搜索功能，agent 修改了 todo.py 和 test_todo.py，pytest 通过。

current_session_diff_summary:
todo.py 新增 search_tasks；test_todo.py 新增 search_tasks 测试。
```

这样模型才能理解“它”是谁。

## 12. AnswerAgent：只回答问题，不改文件

如果 IntentAgent 判断本轮是 `question`，不应该调用 EngineerAgent 去改代码。

可以新增：

```text
minimascoder/agents/answerer.py
```

AnswerAgent 输入：

```text
用户问题
session_summary
recent_turns
repo_map
current_diff
relevant_files
```

输出自然语言回答。

例如用户问：

```text
解释一下刚才为什么用 apply_patch，而不是 write_file
```

AnswerAgent 可以回答：

```text
因为当前文件已经存在，而且只需要局部修改。apply_patch 会匹配 old_text 并只替换一处，更容易审查，也能避免整文件覆盖导致误删。
```

这类问题不应该触发写文件。

## 13. verification 意图怎么处理

如果用户说：

```text
再运行一遍测试
```

系统不需要重新规划和修改代码，只需要在当前 session workdir 中运行验证命令。

验证命令来源可以按优先级选择：

```text
1. 最近一个 turn 的 plan.verification_command
2. session 中保存的 last_verification_command
3. 根据项目类型猜测：
   - 有 pytest.ini 或 test_*.py -> python -m pytest -q
   - 有 C++/main.cpp -> g++ ... -o main，然后运行样例
```

执行后把结果写入新的 turn：

```text
turn_004/command_results.jsonl
turn_004/final_report.md
```

这样“验证”也是会话中的一轮。

## 14. status_request 意图怎么处理

如果用户问：

```text
现在改了哪些文件？
```

系统不需要调用 Engineer，也不需要改代码。

它可以直接读取：

```text
session.json
session_diff.patch
最近 turn 的 final_report.md
command_results.jsonl
```

然后总结：

```text
当前会话已修改 todo.py 和 test_todo.py。
最近一次验证命令是 python -m pytest -q，returncode=0。
当前修改尚未应用回原项目。
```

这类回答可以由代码生成，也可以交给 AnswerAgent 润色。

## 15. apply_request 意图怎么处理

如果用户说：

```text
把修改写回原项目
```

SessionManager 应该执行：

```text
apply_session(session_dir)
```

它把：

```text
sessions/session_xxx/workdir
```

复制回：

```text
source_repo
```

注意仍然应该跳过：

```text
.env
__pycache__
*.pyc
*.exe
*.o
*.obj
```

应用后更新：

```text
session.json
has_unapplied_changes = false
```

## 16. conversation.jsonl 怎么设计

每轮对话都写一行 JSON：

```json
{
  "time": "2026-08-30T15:30:00",
  "turn": 1,
  "role": "user",
  "content": "请添加 search_tasks(keyword)"
}
```

agent 响应也写进去：

```json
{
  "time": "2026-08-30T15:31:10",
  "turn": 1,
  "role": "agent",
  "intent": "coding_task",
  "content": "已修改 todo.py 和 test_todo.py，pytest 通过"
}
```

这样多轮历史不是只存在内存里，而是落盘保存。

## 17. session.json 怎么设计

可以保存：

```json
{
  "session_id": "session_20260830_153000",
  "title": "给 todo_app 添加搜索功能",
  "source_repo": "examples/todo_app",
  "workdir": "sessions/session_20260830_153000/workdir",
  "created_at": "2026-08-30T15:30:00",
  "updated_at": "2026-08-30T15:40:00",
  "turn_count": 3,
  "status": "active",
  "has_unapplied_changes": true,
  "last_verification_status": "passed",
  "last_verification_command": "python -m pytest -q",
  "changed_files": ["todo.py", "test_todo.py"],
  "summary": "已为 TodoList 添加 search_tasks(keyword)，并让搜索支持大小写不敏感。"
}
```

这个文件让网页端和 CLI 可以快速显示 session 状态。

例如网页端的历史会话列表不需要读取整个 `conversation.jsonl`，只要读取每个 `session.json`，就能显示：

```text
会话标题
原项目路径
最后更新时间
是否有未应用修改
最近一次测试是否通过
简短摘要
```

其中 `title` 可以由第一次用户输入生成，也可以让 IntentAgent 或另一个轻量 LLM 调用自动总结。`status` 可以先设计得简单一些：

```text
active：正在使用
closed：用户主动结束
applied：修改已经应用回原项目
```

这不是必须一步到位实现的复杂功能，但提前在数据结构中留下位置，会让后续网页端展示和历史恢复更自然。

## 18. session diff 和 turn diff

多轮模式中需要两种 diff。

### 18.1 turn diff

表示某一轮用户输入造成的修改。

例如：

```text
turn_001 添加 search_tasks
turn_002 支持正则
```

每个 turn 都有自己的：

```text
turn_diff.patch
```

### 18.2 session diff

表示整个 session 当前 workdir 相对于原项目的累计修改。

例如：

```text
session_diff.patch
```

它包含所有 turn 累计之后的最终差异。

### 18.3 为什么两种 diff 都需要

如果只有 session diff，用户不知道每一轮分别改了什么。

如果只有 turn diff，用户不知道最终要应用回原项目的完整修改是什么。

两者都保留，更方便审查。

## 19. 网页端怎么升级

当前网页端已经支持单次 run。升级后建议增加一个“会话模式”。

页面结构可以变成：

```text
左侧：
  Session 列表
  新建 Session
  继续历史 Session
  当前项目路径

中间：
  聊天记录
  用户输入框
  发送按钮

右侧：
  当前状态
  turn 列表
  session diff
  当前文件列表
  命令结果
```

左侧的 Session 列表应该来自 `SessionManager.list_sessions()`，每一项可以显示：

```text
标题：给 todo_app 添加搜索功能
项目：examples/todo_app
状态：有未应用修改 / 已应用 / 已关闭
最近更新：2026-08-30 15:40
测试状态：passed / failed / not_verified
```

用户点击某个历史 session 后，网页端加载：

```text
session.json
conversation.jsonl
working_memory.json
session_diff.patch
turns/
```

然后把聊天记录、当前状态、累计 diff 和 turn 列表恢复出来。用户继续输入时，新的 turn 仍然写入这个 session，不会新建另一个 workdir。

用户体验类似：

```text
用户输入：添加搜索功能
页面显示：turn_001 running
完成后显示：pytest passed

用户继续输入：再让它支持正则
页面显示：turn_002 running
完成后显示：diff 更新
```

网页端也应该保留单次 run 模式，因为它适合快速任务。

因此网页端最终可以有两个入口：

```text
快速任务：创建一次 run，执行完就结束
开发会话：创建或恢复一个 session，可以连续多轮交互
```

## 20. CLI 怎么升级

新增命令：

```powershell
python -m minimascoder chat --repo examples/todo_app
```

这表示基于某个项目创建一个新的历史会话。系统会在 `sessions/` 下新建一个 session 目录，并复制项目到该 session 的独立 `workdir`。

进入交互：

```text
MiniMAS> 请添加搜索功能
MiniMAS> 再让它支持正则
MiniMAS> 解释一下现在改了什么
MiniMAS> 再运行测试
MiniMAS> /apply
MiniMAS> /exit
```

也可以支持加载旧 session：

```powershell
python -m minimascoder chat --session sessions/session_20260830_153000
```

这表示恢复一个已经存在的会话。恢复后，用户继续输入的内容会追加到这个 session 的 `conversation.jsonl`，新的修改也继续发生在这个 session 的 `workdir` 中。

还可以增加一个历史列表命令：

```powershell
python -m minimascoder sessions
```

用于显示本地保存过的历史会话，例如：

```text
session_20260830_101500  给 todo_app 添加搜索功能  passed  有未应用修改
session_20260830_143000  重构 C++ 输入输出逻辑     failed  有未应用修改
session_20260830_160200  修改 README 文档          applied 已应用
```

新增应用命令：

```powershell
python -m minimascoder apply-session sessions/session_xxx --yes
```

## 21. 具体实现顺序

建议分四步实现，避免一次改太多。

### 第一步：实现 SessionManager 和 CLI chat

新增：

```text
minimascoder/session.py
minimascoder/agents/intent.py
minimascoder/agents/answerer.py
```

先只做命令行多轮会话。

目标：

```text
可以创建 session
可以列出历史 session
可以恢复历史 session
可以多轮输入
可以调用 IntentAgent 判断意图
coding_task 可以复用 Orchestrator
question 可以由 AnswerAgent 回答
conversation.jsonl 可以保存
每个 session 都有独立 workdir
```

### 第二步：改造 Orchestrator 支持已有 workdir

让 Orchestrator 支持：

```python
run(task, repo, run_dir=None, workdir=None, copy_repo=True)
```

这样 session turn 可以复用：

```text
sessions/session_xxx/workdir
```

### 第三步：补充 turn diff 和 session diff

实现：

```text
turn_diff.patch
session_diff.patch
session_report.md
```

每轮结束后更新 session 元信息。

### 第四步：升级网页端

新增网页 API：

```text
POST /api/session
GET  /api/sessions
GET  /api/session
POST /api/session/message
POST /api/session/apply
```

前端增加会话列表、聊天区和 turn 列表。

## 22. 实现时要注意的几个问题

### 22.1 不要破坏现有 run 模式

现有单次运行已经能工作，应该继续保留。

多轮会话应作为新增能力，而不是替换原能力。

### 22.2 IntentAgent 失败时要有 fallback

优先使用 LLM 判断意图，但 LLM 可能失败。

所以要保留简单规则兜底：

```text
/exit 或 exit -> exit
/apply 或 写回 -> apply_request
测试 / pytest / 编译 -> verification
修改 / 添加 / 实现 / 修复 -> coding_task
其他 -> question
```

规则只是兜底，不是主判断。

### 22.3 question 不能误触发写文件

如果意图是 question，只能调用 AnswerAgent。

不能进入 EngineerAgent，也不能执行写工具。

这是多轮会话里非常重要的安全边界。

### 22.4 apply 要用户确认

无论 CLI 还是网页端，写回原项目都必须显式确认：

```powershell
--yes
```

或网页端确认弹窗。

### 22.5 session workdir 是持续状态

session 模式中，后续 turn 都在同一个 workdir 上继续工作。

因此如果用户不满意某一轮修改，后续可以考虑增加：

```text
回滚到某个 turn
丢弃当前 session
```

这可以作为后续增强，不必第一版完成。

## 23. 升级后的整体架构

升级后项目架构是：

```text
CLI / Web
  |
  v
SessionManager
  |
  +-- IntentAgent：判断本轮用户意图，生成 normalized_task
  +-- AnswerAgent：回答问题，不修改文件
  +-- Orchestrator：执行 coding_task
  +-- Runner：执行 verification
  +-- Reporter：生成 turn/session 报告
```

单次 run 模式仍然是：

```text
CLI / Web
  |
  v
Orchestrator
```

## 24. 升级后的项目亮点

完成升级后，MiniMAS Coder 会从“单次任务型 coding agent”提升为“会话型 coding agent”。

新的亮点包括：

1. 支持连续多轮开发。
2. 支持用户基于上一轮结果继续修改。
3. 支持只问问题、不改代码。
4. 使用 LLM 判断意图，比关键词规则更自然。
5. 使用 normalized_task 解决“它”“继续”“刚才那个”等上下文依赖表达。
6. 一个 session 共享持续 workdir，更接近真实开发环境。
7. 同时保留 turn diff 和 session diff，方便审查。
8. 单次 run 模式仍然可用，兼容已有功能。

## 25. 答辩时可以怎么解释

可以这样讲：

> 原始版本的 MiniMAS Coder 支持一次性编程任务，但真实 coding agent 往往需要和用户持续交互。用户可能先让 agent 添加一个功能，随后继续要求优化、补测试、解释设计或重新验证。因此我计划在现有 Orchestrator 外层增加 SessionManager，引入 session 和 turn 的概念。Session 保存持续 workdir、会话摘要和累计 diff，Turn 保存每轮用户输入、意图判断、执行日志和本轮 diff。每轮输入先由 IntentAgent 结合会话上下文判断意图，并生成完整的 normalized_task。如果是 coding_task，就交给 Orchestrator 执行；如果只是 question，就由 AnswerAgent 回答，不修改文件；如果是 verification 或 apply_request，则走专门流程。这样既保留了原有单轮 agent 的可靠执行闭环，又让系统具备更自然的多轮交互能力。
