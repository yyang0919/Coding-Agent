# MiniMAS Coder 最终设计草案

## 1. 项目定位

MiniMAS Coder 是一个从零实现的轻量级多角色 coding agent。它通过大语言模型完成任务理解、规划和代码修改决策，通过本地程序自行实现文件读写、命令执行、工具调用、模型输出解析、Agent 状态管理、上下文构造、错误恢复、验证闭环、运行日志和最终报告。

项目不使用任何 agent 框架或 SDK：

```text
不使用 LangChain
不使用 LangGraph
不使用 LlamaIndex
不使用 AutoGen
不使用 CrewAI
不使用 OpenAI Agents SDK
```

允许使用普通大模型 API 客户端或 OpenAI 兼容接口，但文件工具、命令执行、上下文管理、循环终止和错误处理都由本地代码实现。

## 2. 总体思路

系统不是“让模型自由操作电脑”，而是：

```text
LLM 负责思考和代码决策
本地工具负责真实执行
Orchestrator 负责流程控制
Verifier 负责客观验证
ContextManager 负责提供恰当上下文
```

整体闭环：

```text
用户任务
  ↓
创建 run 目录
  ↓
复制项目到 sandbox
  ↓
扫描项目结构与符号
  ↓
Planner 制定计划
  ↓
Engineer 读取/搜索/修改文件
  ↓
Runner 执行验证命令
  ↓
Verifier 判断是否通过
  ↓
失败则更新上下文并返工
  ↓
成功则生成 diff 和报告
```

核心原则：

```text
模型不能直接操作真实项目
模型不能绕过工具执行文件修改
模型不能自称完成后直接结束
系统最终成功必须由 Verifier 基于真实证据判断
```

## 3. 角色设计

为了避免串行 MAS 过重，系统只保留少量核心角色。

### 3.1 Orchestrator

Orchestrator 是普通 Python 控制器，不调用 LLM。它是系统的状态机和调度器。

职责：

```text
初始化 AgentState
创建 sandbox
调用 Planner
循环调用 Engineer
执行工具请求
调度 Runner
调用 Verifier
触发必要的 replan
控制最大步数和最大重试次数
处理异常和非法模型输出
记录事件
生成最终报告
```

模型负责判断下一步要做什么，Orchestrator 负责决定这一步能不能做、怎么执行、何时停止。

### 3.2 PlannerAgent

PlannerAgent 调用 LLM，默认只在任务开始时运行一次。

职责：

```text
理解用户任务
结合 repo map 制定计划
推测目标文件
给出验收标准
给出推荐验证命令
判断是否允许新增或修改测试
```

输出 JSON：

```json
{
  "goal": "为 todo 应用添加 search_tasks 功能",
  "steps": [
    "阅读 todo.py 和测试文件",
    "确认 TodoList 数据结构",
    "实现 search_tasks(keyword)",
    "补充测试",
    "运行 pytest 验证"
  ],
  "target_files": ["todo.py", "test_todo.py"],
  "verification_command": "python -m pytest -q",
  "test_policy": "allow_add_tests",
  "acceptance_criteria": [
    "search_tasks 支持大小写不敏感搜索",
    "pytest 全部通过"
  ]
}
```

Planner 不能读写文件，也不运行命令。

### 3.3 Replan 机制

Planner 默认只调用一次，但系统保留重规划触发条件，避免初始计划错误导致卡死。

触发 replan 的情况：

```text
目标文件不存在
连续两次 apply_patch 失败
Verifier 连续失败且错误原因变化很大
Engineer 明确输出 replan_request
```

重规划仍然由 Orchestrator 控制，最多触发 1 次，避免规划循环。

### 3.4 EngineerAgent

EngineerAgent 调用 LLM 多轮，是主要执行者。

职责：

```text
读取相关文件窗口
搜索代码
分析测试失败
使用 apply_patch 修改代码
请求运行验证命令
根据 Verifier 反馈返工
必要时请求 replan
```

Engineer 不能直接执行系统命令，只能向 Orchestrator 提交动作。Orchestrator 根据动作类型和安全策略决定是否执行。

Engineer 的 final 不等于系统最终成功。最终成功必须由 Verifier 判断。

### 3.5 Runner

Runner 不是 LLM agent，是本地命令执行模块。

职责：

```text
执行 Engineer 请求的命令
捕获 stdout/stderr/returncode
处理 timeout
记录 command_results
```

`run_command` 不作为普通 ToolRegistry 工具暴露给模型。Engineer 只能输出 `run_command` 动作，真正执行由 Runner 内部调用 ShellTools 完成。

### 3.6 Verifier

Verifier 规则驱动，不依赖模型。

职责：

```text
检查是否有实际修改
检查 workdir 与 source_repo 是否存在非空 diff
检查是否运行过验证命令
检查最近验证命令 returncode 是否为 0
检查是否修改敏感文件
检查是否删除或弱化已有测试
检查是否运行全量验证命令，而不是只跑新增测试
决定是否需要重试
```

Verifier 只判断“当前 workdir 是否满足完成条件”。`diff.patch` 文件由 Reporter 在最终阶段生成。

### 3.7 Reporter

Reporter 规则生成最终产物：

```text
diff.patch
final_report.md
metrics.json
```

## 4. AgentState 设计

多个角色通过共享状态协作。

```text
AgentState 是共享黑板，不是简单聊天历史。
```

主要字段：

```text
task                  用户任务
source_repo           原始项目路径
workdir               沙盒工作目录
run_dir               本次运行目录
repo_tree             文件树
repo_map              符号级仓库地图
plan                  Planner 计划
target_files          目标文件
acceptance_criteria   验收标准
test_policy           测试文件策略
changed_files         已修改文件
dirty_files           修改后需要重新读取或刷新索引的文件
read_windows          已读取文件窗口
command_results       命令结果
verification          验证结果
latest_error          最近错误
retry_count           重试次数
replan_count          重规划次数
step_count            总步数
success               是否成功
finished              是否结束
```

上下文系统也挂在 state 上：

```text
working_memory        当前状态摘要
repo_memory           项目结构和代码索引
event_memory          运行事件历史
lessons_memory        可选跨任务经验库
```

## 5. 上下文管理总原则

上下文管理采用：

```text
Context Engineering + 轻量分层记忆
```

目标不是保存越多越好，而是在有限上下文中给当前角色提供最有价值的信息。

核心原则：

```text
不把完整历史直接塞给模型
不把整个仓库直接塞给模型
每次调用模型前动态生成 Context Packet
文件修改后及时标记缓存失效
超预算时优先摘要、降级和检索，而不是直接硬截断
```

## 6. 轻量记忆设计

本项目采用：

```text
3 层主记忆 + 1 个可选经验库
```

三层主记忆用于一次任务内的上下文管理：

```text
Working Memory：当前状态
Repo Memory：项目结构和代码索引
Event Memory：运行事件历史
```

可选经验库用于跨任务复用：

```text
Lessons Memory：成功经验和修复策略
```

原先容易显得过重的 Semantic Memory 不单独成层，而是合并进 Working Memory 和 Repo Memory：

```text
当前任务事实、测试期望、最近错误原因 -> Working Memory
文件摘要、函数/类/测试索引 -> Repo Memory
```

### 6.1 Working Memory

Working Memory 是当前状态摘要，面向下一步决策。

它回答：

```text
我现在在做什么？
当前阶段是什么？
最新错误是什么？
哪些文件已经改过？
验证是否通过？
下一步应该注意什么？
当前任务有哪些关键事实？
```

典型内容：

```json
{
  "current_phase": "fix_after_test_failure",
  "active_goal": "修复 search_tasks 的大小写问题",
  "active_plan_step": "根据 pytest 失败信息修复实现",
  "changed_files": ["todo.py"],
  "latest_error": "test_search_tasks_case_insensitive failed",
  "verification_status": "failed",
  "retry_count": 1,
  "facts": [
    "用户要求 search_tasks 大小写不敏感",
    "测试要求 keyword 匹配任务文本"
  ]
}
```

### 6.2 Repo Memory

Repo Memory 是项目结构和代码索引。

内容：

```text
文件树
关键文件
函数名
类名
方法名
import
测试函数
入口文件
依赖文件
文件摘要
```

示例：

```text
todo.py
  class TodoList
  functions:
    add_task(text)
    remove_task(index)
    mark_done(index)
    list_tasks()
  summary:
    定义 TodoList，内部使用 list[dict] 保存任务。

test_todo.py
  tests:
    test_add_task()
    test_remove_task()
```

实现方式：

```text
Python 文件使用 ast 提取符号
README/配置文件只提取摘要
忽略 .git、.venv、__pycache__、node_modules
```

作用是帮助模型定位相关文件，避免读取全仓库。

### 6.3 Event Memory

Event Memory 是按时间追加的运行事件历史。

它回答：

```text
之前发生过什么？
工具何时被调用？
读过哪些文件？
改过哪些文件？
运行过哪些命令？
测试在哪里失败？
是否发生过解析错误或安全拦截？
```

示例：

```json
[
  {
    "step": 1,
    "type": "tool_call",
    "tool": "read_file_window",
    "path": "todo.py",
    "ok": true
  },
  {
    "step": 2,
    "type": "tool_call",
    "tool": "apply_patch",
    "path": "todo.py",
    "ok": true
  },
  {
    "step": 3,
    "type": "command",
    "command": "python -m pytest -q",
    "returncode": 1
  }
]
```

Working Memory 和 Event Memory 的区别：

```text
Working Memory = 当前状态快照
Event Memory = 历史事件时间线
```

### 6.4 Lessons Memory

Lessons Memory 是可选的跨任务经验库。主流程不依赖它。

内容：

```json
{
  "category": "feature_with_pytest",
  "strategy": "先读测试和源码，确认数据结构，做最小实现，再运行 pytest",
  "commands": ["python -m pytest -q"],
  "file_patterns": ["*.py", "test_*.py"],
  "success_count": 1
}
```

实现方式：

```text
任务成功后写入 memory/lessons.json
新任务开始时用关键词匹配检索 1-2 条经验
```

## 7. Context Packet 设计

每次调用 LLM 前，ContextManager 生成 Context Packet。

### 7.1 Planner Context Packet

包含：

```text
用户任务
repo_tree
repo_map 摘要
相关 lessons
约束说明
```

不包含：

```text
冗长工具日志
完整文件内容
命令输出全文
```

### 7.2 Engineer Context Packet

包含：

```text
用户任务
Planner 计划
Working Memory
相关 repo map
已读取文件窗口
最近重要事件
最近错误和 Verifier 反馈
相关 lessons
工具列表和 JSON 协议
```

不包含：

```text
完整事件时间线
无关文件全文
旧命令输出全文
已经 dirty 的旧文件窗口
```

## 8. 缓存失效规则

ContextManager 维护已读取窗口和文件摘要缓存。文件被修改后，旧上下文不能继续当作事实使用。

规则：

```text
apply_patch 成功后，将该文件加入 dirty_files
write_file 成功后，将该文件加入 dirty_files
dirty 文件的旧 read_windows 不再进入 Engineer Context Packet
必要时自动刷新该文件的 repo map 条目
Engineer 若需要继续编辑 dirty 文件，应重新 read_file_window
```

这个规则避免模型基于旧代码继续做错误修改。

## 9. 记忆检索与排序

候选内容来源：

```text
repo map 条目
已读文件窗口
working memory facts
event memory 事件
lessons memory 经验
latest error
```

评分公式：

```text
score = 0.5 * relevance + 0.3 * importance + 0.2 * recency
```

relevance 基于任务关键词、文件名、函数名、测试名、错误类型和 Planner target_files。

importance 优先保留用户明确要求、pytest 失败、Verifier 失败原因、最近修改文件、安全策略拒绝和目标文件内容。

recency 让最近发生的事件获得更高分数。

## 10. Token 预算策略

不直接截断，而是按区域预算组装上下文。

示例预算：

```text
任务和约束：10%
计划：10%
Working Memory：15%
Repo Memory：20%
文件窗口：30%
错误和验证反馈：10%
Lessons：5%
```

超预算时降级顺序：

```text
1. 移除低相关事件
2. 用事件摘要替代完整工具输出
3. 缩小文件窗口
4. 缩短 repo map
5. 减少 lessons 数量
6. 最后才截断普通文本
```

## 11. 文件上下文策略

避免粗暴读取大文件全文。

默认工具：

```text
read_file_window(path, start, end)
search_text(pattern, path)
```

推荐流程：

```text
1. 先从 repo map 判断目标文件
2. 用 search_text 找函数或测试位置
3. 用 read_file_window 读取局部片段
4. 修改时使用 apply_patch 精确替换
```

`read_file` 只用于小文件，如 README、配置文件、小型测试文件。

## 12. 编辑策略

默认修改方式是 `apply_patch`，不是整文件覆盖。

规则：

```text
apply_patch 是首选编辑工具
write_file 只用于创建新文件，或覆盖很小的文件
禁止用 write_file 覆盖大型已有源码文件
每一轮最多执行一个写操作
写操作成功后必须进入验证或重新读取相关窗口
```

这样可以降低误删无关代码的风险，也更符合真实 coding agent 的最小修改原则。

## 13. 测试文件保护策略

测试文件需要特别处理，避免 agent 通过弱化测试“伪通过”。

默认策略：

```text
禁止删除已有测试
禁止改写已有断言使测试变弱
默认不修改已有测试文件
```

如果用户明确要求补充测试：

```text
允许新增测试文件
允许向已有测试文件追加新测试
不允许删除或弱化原有测试
Verifier 检查测试文件 diff 中是否出现大段删除
```

演示任务“补充 pytest 测试”应使用 `test_policy = allow_add_tests`。

## 14. 失败反思机制

每次验证失败，生成 Failure Note：

```json
{
  "type": "failure",
  "command": "python -m pytest -q",
  "error": "test_search_tasks_case_insensitive failed",
  "likely_cause": "搜索实现可能未做大小写归一化",
  "next_hint": "检查 keyword 和任务文本是否都 lower()"
}
```

该信息进入：

```text
Working Memory.latest_error
Working Memory.facts
Event Memory
下一轮 Engineer Context Packet
```

任务成功后，生成 Lesson：

```json
{
  "category": "feature_with_pytest",
  "lesson": "新增搜索功能时，应优先检查测试中的大小写、空输入、无匹配等边界条件。",
  "commands": ["python -m pytest -q"]
}
```

写入 Lessons Memory。

## 15. 工具系统

实现 `ToolRegistry`，负责注册和执行本地工具。

暴露给 Engineer 的普通工具：

```text
list_tree
inspect_project
read_file_window
read_file
search_text
apply_patch
write_file
```

不作为普通工具暴露给 Engineer 的内部能力：

```text
ShellTools.run_command
```

Engineer 通过 `run_command` 动作申请执行命令，Runner 再调用 ShellTools。

工具调用统一格式：

```json
{
  "ok": true,
  "tool": "apply_patch",
  "output": "patched todo.py",
  "error": null
}
```

失败格式：

```json
{
  "ok": false,
  "tool": "apply_patch",
  "output": "",
  "error": "old_text not found"
}
```

## 16. JSON 动作协议

Engineer 可以输出四类动作。

### 16.1 单个工具调用

```json
{
  "type": "tool_call",
  "tool": "search_text",
  "args": {
    "pattern": "search_tasks",
    "path": "."
  }
}
```

### 16.2 批量只读工具调用

为了减少不必要的 LLM 往返，Engineer 可以在一轮中请求多个只读工具。

```json
{
  "type": "tool_calls",
  "calls": [
    {
      "tool": "read_file_window",
      "args": {"path": "todo.py", "start": 1, "end": 120}
    },
    {
      "tool": "read_file_window",
      "args": {"path": "test_todo.py", "start": 1, "end": 120}
    }
  ]
}
```

约束：

```text
tool_calls 只能包含只读工具
只读工具包括 list_tree、inspect_project、read_file_window、read_file、search_text
批量动作中不能包含 apply_patch、write_file、run_command
```

### 16.3 请求运行命令

```json
{
  "type": "run_command",
  "command": "python -m pytest -q"
}
```

### 16.4 请求重规划

```json
{
  "type": "replan_request",
  "reason": "Planner 目标文件不存在，需要重新判断项目结构"
}
```

### 16.5 Final

```json
{
  "type": "final",
  "message": "修改已完成"
}
```

### 16.6 非法输出处理

如果模型输出不是合法 JSON：

```text
Orchestrator 记录 parse_error
写入 Event Memory
更新 Working Memory
下一轮要求 Engineer 重新输出合法 JSON
```

## 17. 沙盒、交付机制和运行产物

默认运行模式是 sandbox 模式。所有修改只发生在：

```text
runs/.../workdir/
```

原项目不直接被修改。

每次任务创建：

```text
runs/run_YYYYMMDD_HHMMSS/
  workdir/
  task.txt
  repo_tree.txt
  repo_map.json
  plan.json
  events.jsonl
  observations.jsonl
  tool_calls.jsonl
  command_results.json
  verification.json
  diff.patch
  final_report.md
  metrics.json
```

结果交付方式：

```text
默认只生成 diff.patch 和 final_report.md
用户可以查看 diff 后手动应用
后续可提供 apply-run 命令，将指定 run 的 diff 应用回原项目
也可提供 --in-place 模式直接修改原项目，但默认关闭
```

这样既保护原项目，又能让 coding agent 的修改成果可交付。

## 18. 安全策略

### 18.1 路径安全

```text
所有文件操作必须在 workdir 内
禁止路径逃逸
禁止访问 .env
禁止访问 *.pem、*.key
禁止写入密钥、token、证书类文件
```

### 18.2 命令安全

命令执行使用：

```text
subprocess.run(args, shell=False, timeout=30)
```

默认允许：

```text
python -m pytest
pytest
python xxx.py
git diff
git status
```

默认禁止：

```text
shell 控制符：&&、||、;、|、>、<
rm / del / format / shutdown
pip install
git reset / git checkout / git clean
交互式命令
网络下载后执行
```

## 19. Verifier 完成标准

成功条件：

```text
1. 有文件修改
2. workdir 与 source_repo 存在非空 diff
3. 至少运行一次验证命令
4. 最近验证命令 returncode == 0
5. 没有安全违规
6. 没有删除或弱化已有测试
7. 若用户要求测试，必须有 pytest 通过记录
8. 验证命令应覆盖整个项目，而不是只运行新增测试
```

失败则：

```text
latest_error 写入 Working Memory
失败事件写入 Event Memory
失败原因写入 Working Memory.facts
Orchestrator 返回 Engineer 继续修复
```

最大重试次数：

```text
max_retries = 3
```

最大步骤：

```text
max_steps = 20
```

## 20. 推荐演示任务

`examples/todo_app` 初始功能：

```text
add_task
remove_task
mark_done
list_tasks
```

演示指令：

```text
请为 examples/todo_app 添加 search_tasks(keyword) 功能，要求支持大小写不敏感搜索；
补充 pytest 测试，并运行测试直到全部通过。
```

展示点：

```text
repo map
context packet
批量只读工具调用
apply_patch 最小修改
pytest 验证
失败返工
diff.patch
final_report.md
```

## 21. 实现路线

第一阶段：

```text
CLI
AgentState
Sandbox
Logger
ToolRegistry
FileTools
ShellTools
RepoScanner
Verifier
Reporter
```

第二阶段：

```text
LLM Client
PlannerAgent
EngineerAgent
JSON 动作协议解析
Orchestrator 主循环
```

第三阶段：

```text
ContextManager
Working Memory
Repo Memory
Event Memory
Context Packet
记忆检索打分
缓存失效规则
失败反思
```

第四阶段：

```text
Lessons Memory
apply-run 交付命令
demo project
测试用例
README.md
README.txt
视频脚本
```

## 22. 答辩表述

可以这样介绍：

```text
我的系统采用轻量级多角色 coding agent 架构，而不是复杂多智能体聊天系统。
Planner 负责规划，Engineer 负责代码修改，Verifier 负责基于真实测试结果验证。
Orchestrator 是普通程序实现的状态机，负责状态流转、工具执行、错误处理、重规划触发和终止条件。

在执行层面，Engineer 不能直接操作真实项目，也不能直接执行命令。
所有文件修改都通过本地工具发生在 sandbox 的 workdir 中，默认使用 apply_patch 做最小修改。
命令执行由 Runner 使用 shell=False 和 allowlist 完成，最终是否成功由 Verifier 根据 returncode、非空 diff、测试保护策略和安全策略判断。

在上下文管理上，我没有简单把历史截断，而是实现了面向 coding agent 的轻量分层记忆。
Working Memory 保存当前状态快照，Repo Memory 保存仓库结构和符号索引，Event Memory 保存完整事件时间线。
对于跨任务经验，系统额外提供可选的 Lessons Memory，用于复用成功任务中的修复策略。
每次调用模型前，ContextManager 根据角色、阶段、相关性、重要性和时间近度生成 Context Packet，并在文件修改后使旧窗口缓存失效。
```

## 23. 最终版本定位

最终项目可以概括为：

```text
MiniMAS Coder 是一个从零实现的轻量级多角色编程智能体。
它由 Orchestrator 控制 Planner、Engineer、Verifier 协作，
通过本地工具在 sandbox 中完成文件读写和命令执行，
通过 Working / Repo / Event Memory 进行上下文工程，
通过 apply_patch、测试保护和规则化 Verifier 保证修改质量，
并用真实测试结果验证任务是否完成。
```
