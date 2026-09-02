# MiniMAS Coder 五项能力升级方案

本文档面向后续实现阶段，目标是把当前 MiniMAS Coder 从“可运行的基础版 coding agent”继续升级为“更像工程系统的 agent”。  
这里重点解决五个问题：

1. 上下文怎么压缩，才能既短又不丢关键状态
2. 记忆怎么组织，才能在多轮会话里持续修正和复用
3. 任务中断后怎么恢复，才能从一致状态继续执行
4. 工具怎么设计，才能减少乱调和误调
5. benchmark 和指标怎么做，才能证明系统真的变强

本文档尽量按照“目标、设计、实现、验证”的顺序组织，方便直接拆成开发任务。

---

## 一、总体原则

这五项能力不应该分别做成五个孤立功能，而应该形成一套闭环。

```text
Context Manager 负责决定模型看什么
Checkpoint 负责决定系统从哪里继续
ToolRegistry 负责决定模型能用什么
Benchmark 负责决定系统是否真的变好
```

它们之间的关系如下。

- 上下文压缩决定模型是否能稳定理解当前状态
- checkpoint 决定任务中断后能否恢复
- 工具注册和选择决定模型是否能正确、受控地执行动作
- benchmark 和 metrics 决定优化是否可量化、可比较

因此，实现顺序建议是：

1. 先做 checkpoint
2. 再做状态化 Context Manager
3. 再做记忆机制
4. 再做工具元数据和候选工具选择
5. 最后做 benchmark 与指标汇总

这样做的原因很简单。checkpoint 是底层状态保存。Context Manager 依赖状态。记忆机制决定历史如何被修正和复用。工具选择依赖上下文和阶段。benchmark 则依赖前面这些过程数据。

---

## 二、上下文压缩升级为状态化 Context Manager

### 2.1 目标

当前系统已经有 Context Packet，但它更接近“把信息整理后发给模型”。下一步要升级成“状态化上下文管理”，也就是不只是压缩文本，而是管理运行状态。

核心目标是：

- 保留必须保留的状态
- 压缩可压缩的历史
- 标记已经失效的信息
- 在压缩后仍能验证正确性

### 2.2 需要保留的状态

以下内容必须长期保留，不能简单摘要掉：

- 用户原始任务
- 当前明确目标
- 验收标准
- 当前计划
- 当前 changed_files
- 当前 diff
- 最近一次验证命令
- 最近一次验证结果
- 最近一次错误
- 当前 workdir 路径
- 安全约束

这些内容属于 Pin State。它们决定系统“现在到底在做什么”。

### 2.3 可以压缩的状态

以下内容可以压缩为结构化摘要：

- 早期 turn 的完整对话
- 已经完成的中间步骤
- 已经结束的命令输出
- 重复出现的错误信息
- 已经过时的文件窗口

压缩后不应该只剩一段自然语言总结，而应该保留结构化字段，例如：

```json
{
  "turn": 3,
  "goal": "让 search_tasks 支持正则",
  "actions": ["修改 todo.py", "修改 test_todo.py"],
  "result": "pytest failed",
  "unresolved": ["正则边界未处理"],
  "important_files": ["todo.py", "test_todo.py"]
}
```

### 2.4 状态结构建议

建议把上下文分成四层：

#### 1. Pinned State
长期保留，不随轮次压缩消失。

```text
task
goal
acceptance_criteria
source_repo
workdir
test_policy
verification_status
latest_error
changed_files
session_summary
```

#### 2. Working State
当前轮必须看到的信息。

```text
current phase
current plan step
recent events
recent command results
dirty files
active diff summary
```

#### 3. Evidence Store
用于支撑模型判断的证据。

```text
read windows
file snippets
command outputs
final_report excerpts
turn_diff patches
```

#### 4. Compressed History
较早轮次的结构化摘要。

```text
turn summaries
successful patterns
failed attempts
user preference hints
```

### 2.5 失效机制

上下文压缩最容易出错的地方，不是摘要不够长，而是旧状态失效后仍然被继续使用。

建议加以下失效规则：

- 文件一旦写入，相关 read_window 标记为 dirty
- 文件内容变化后，旧文件窗口不能直接复用
- turn_diff 改变后，上一轮的局部判断不能直接当作当前事实
- 验证结果改变后，旧的 verification_status 不能覆盖新的结果

建议每个文件窗口增加一个简化签名，例如：

```text
path + start + end + file hash
```

如果文件 hash 变化，则该窗口失效。

### 2.6 压缩后验证

压缩后不应默认正确，应该做一次 Context Audit。建议检查：

- 当前任务是否还在上下文中
- 验收标准是否还在
- 最新错误是否还在
- changed_files 是否和 diff 一致
- 已读取窗口是否已经失效
- 用户问题中的关键文件或函数是否被纳入上下文

### 2.7 接口建议

建议在 `context.py` 中增加以下概念化接口：

```python
build_for_planner(state)
build_for_engineer(state)
build_for_judge(state)
build_for_answer(state)
compress_history(state)
audit_context(packet)
```

其中 `compress_history` 负责生成结构化 turn summary，`audit_context` 负责检查压缩后的上下文是否还保留关键状态。

### 2.8 验收标准

可以通过以下方式验证上下文压缩是否有效：

- 多轮任务后，模型仍能知道当前目标
- 用户问上一轮修改内容时，模型能找到对应文件
- 旧 read_window 被修改后不会继续误用
- 长会话不会因为上下文膨胀而明显退化

---

## 三、记忆机制设计

### 3.1 目标

记忆机制不是简单保存聊天记录，而是让 agent 在多轮会话中始终知道：

- 现在在做什么
- 之前已经做过什么
- 哪些信息已经失效
- 哪些经验可以复用
- 出错后应该怎么修正

因此，记忆机制本质上是一个状态管理系统，而不是摘要系统。

### 3.2 记忆层次

建议保留四层记忆，不再额外引入独立的 Belief Store。  
对于当前项目来说，保留四层已经足够清楚，也不会让实现复杂度过高。

#### 1. Raw Log
原始日志层，只负责留痕，不负责推理。

保存内容包括：

- 用户原始输入
- agent 原始输出
- 工具调用
- 命令结果
- diff
- 报告
- 事件流

特点：

- 永远保留
- 不改写
- 不直接喂给模型
- 只作为证据源

对应到当前项目，主要是：

- `conversation.jsonl`
- `events.jsonl`
- `tool_calls.jsonl`
- `command_results.jsonl`
- `final_report.md`
- `diff.patch`

#### 2. Working Memory
工作记忆层，给模型下一轮看的当前状态。

建议包含：

- 当前任务
- 当前目标
- 当前计划步骤
- 已修改文件
- 最近一次错误
- 最近一次验证状态
- 当前是否有未应用修改
- 当前还没解决的关键问题

特点：

- 每轮刷新
- 只保留当前有效状态
- 不保存太久以前的细节

对应到当前项目，主要是：

- `AgentState.working_memory`
- `SessionMeta.summary`
- `SessionMeta.changed_files`
- `SessionMeta.last_verification_status`
- `SessionMeta.has_unapplied_changes`

#### 3. Episodic Memory
事件记忆层，按 turn 保存每轮发生了什么。

每条记录建议包括：

- turn_id
- 用户意图
- 主要动作
- 修改文件
- 验证结果
- 失败原因
- 下一步建议
- 关键证据引用

示例：

```json
{
  "turn_id": 3,
  "intent": "coding_task",
  "summary": "在 todo.py 中增加 search_tasks，并补充 test_todo.py",
  "result": "pytest failed",
  "files": ["todo.py", "test_todo.py"],
  "evidence": ["turn_003/final_report.md", "turn_003/command_results.jsonl"]
}
```

作用：

- 支持多轮恢复
- 支持问答解释
- 支持 turn 级复盘
- 支持上下文压缩

对应到当前项目，主要是：

- `sessions/session_xxx/turns/turn_001/`
- `turn_diff.patch`
- `intent.json`
- `final_report.md`

#### 4. Lesson Memory
经验记忆层，保存可跨会话复用的成功经验。

只保留成功且稳定的模式，例如：

- Python 项目先读测试再改实现
- C++ 任务先编译再跑样例
- 已有测试默认保护
- 局部修改优先用 apply_patch
- 解释问题优先看相关文件和最近报告

特点：

- 跨 session 复用
- 只存高质量经验
- 不保存冗长细节
- 作为 Planner 和 Engineer 的辅助经验

对应到当前项目，主要是：

- `memory/lessons.json`

### 3.3 记忆更新规则

#### Raw Log
只追加，不删除。

#### Working Memory
每轮重算。

更新来源：

- 当前任务
- 最新 turn
- 最新验证结果
- 当前 changed_files
- 当前 diff
- 当前错误
- 当前用户修正

#### Episodic Memory
每个 turn 结束后写一条。

如果 turn 成功，就记录成功模式。  
如果 turn 失败，就记录失败原因和后续建议。

#### Lesson Memory
只从成功任务中抽取。  
如果某条经验反复失败，就降低其权重。

### 3.4 用户修正怎么处理

用户否定旧信息时，不删历史，只改当前状态。

例如用户先说：

```text
入口文件是 main.py
```

后来又说：

```text
刚才说错了，入口文件是 app.py
```

处理方式：

1. Raw Log 保留两条原话
2. Working Memory 更新为 `app.py`
3. 当前上下文只显示 `app.py`
4. 旧的 `main.py` 作为历史证据保留，但不再作为当前事实

如果你想记录得更明确一点，可以加一个轻量修正列表：

```json
{
  "target": "入口文件",
  "old": "main.py",
  "new": "app.py"
}
```

这样比单独做一个复杂 Belief Store 更轻，也更适合你现在的项目。

### 3.5 上下文压缩规则

压缩不是摘要全文，而是筛选当前最有用的信息。

#### 必须保留

- 任务目标
- 验收标准
- 当前计划
- 当前 diff
- 当前修改文件
- 当前错误
- 最近验证结果
- 最近修正信息

#### 可以压缩

- 早期对话原文
- 已完成步骤
- 重复命令输出
- 旧错误
- 旧文件窗口

#### 必须失效

- 被修改过的旧 read_window
- 已被新事实覆盖的旧判断
- 已过期的局部上下文

建议给文件窗口增加一个简单失效条件：

```text
path + 行号范围 + 文件 hash
```

文件 hash 变化后，这个窗口自动失效。

### 3.6 检索规则

下一轮构造上下文时，不是把所有记忆都塞给模型，而是按任务类型检索。

#### coding_task
优先取：

- 当前任务
- 当前计划
- 当前修改文件
- 最近错误
- 最近命令结果
- 相关文件窗口
- 最近 turn summary

#### question
优先取：

- relevant_files
- 最近报告
- 最近 diff
- 最近对话
- 当前 session summary

#### verification
优先取：

- 最近验证命令
- 最近命令结果
- 当前 diff
- 当前 changed_files
- 当前 test_policy

#### status_request
优先取：

- session meta
- 当前 diff
- 当前验证状态
- 最新 turn summary

### 3.7 记忆刷新流程

每一轮处理完后，建议按这个顺序刷新：

```text
1. 追加 raw log
2. 更新 turn summary
3. 更新 working memory
4. 失效旧文件窗口
5. 更新 session summary
6. 必要时抽取 lesson
```

这样模型下一轮看到的是当前可用状态，不是旧历史堆积。

### 3.8 验收标准

记忆机制可以通过以下方式验证：

- 多轮任务后，模型仍能知道当前目标
- 用户问上一轮修改内容时，模型能找到对应文件
- 用户否定旧信息后，模型会改用新结论
- 旧 read_window 被修改后不会继续误用
- 长会话不会因为上下文膨胀而明显退化

---

## 四、增加 checkpoint，实现任务中断恢复

### 3.1 目标

当前系统已经能保存 run、session 和 turn，但还不足以保证“中断后无损恢复”。  
checkpoint 的目标是让系统在任意动作之后都能恢复到一致状态，而不是只能重新开始。

### 3.2 checkpoint 的粒度

建议采用“动作级 checkpoint”。

每次模型输出一个动作并执行完后，保存一次 checkpoint。  
这比只在 turn 结束后保存更安全，因为 turn 中可能包含多次修改和多次命令。

### 3.3 checkpoint 需要保存什么

建议保存以下内容：

- 当前 AgentState
- 当前 workdir 位置
- 当前 step_count
- 当前 action_id
- 当前 phase
- 已修改文件列表
- 最近命令结果
- 当前验证状态
- 当前 diff 摘要
- 当前转写后的工作记忆

可以把它保存为：

```text
checkpoint.json
```

也可以按动作写成目录：

```text
checkpoints/checkpoint_0008.json
checkpoints/checkpoint_0008.workdir/
```

### 3.4 恢复流程

恢复时不能直接重新执行整个任务，而应该按下面顺序检查：

1. 找到最近完整 checkpoint
2. 检查 workdir 是否存在
3. 检查状态文件是否可读
4. 检查最后一个 action 是否已经完成
5. 如果动作已经完成，不重复执行
6. 从下一步继续 EngineerAgent 循环

### 3.5 幂等性要求

恢复机制最容易出问题的地方是重复执行写操作。  
因此每个动作都应该有 action_id，例如：

```json
{
  "action_id": "turn_003_step_02",
  "type": "apply_patch",
  "status": "completed"
}
```

恢复时如果发现这个 action 已经完成，就不再重复 apply_patch。

### 3.6 建议的实现方式

建议在以下位置增加 checkpoint 逻辑：

- `RunLogger`
- `SessionManager`
- `Orchestrator`
- `file_tools.apply_patch`
- `file_tools.write_file`

最简单的方案是：

- 写操作前保存 checkpoint
- 写操作后更新 checkpoint 状态
- 命令执行后记录 command checkpoint

### 3.7 恢复接口建议

建议增加这些接口：

```python
save_checkpoint(state, reason)
load_latest_checkpoint(run_dir)
restore_checkpoint(run_dir, checkpoint_id)
is_action_completed(action_id)
```

如果做 session 级恢复，也可以增加：

```python
restore_session(session_dir)
resume_turn(session_dir)
```

### 3.8 验收标准

checkpoint 功能可以通过以下情况验证：

- 人为终止程序后可以继续执行
- 已完成的 patch 不会被重复应用
- 最近一次成功状态不会丢失
- 恢复后仍然能继续生成报告和 diff

---

## 五、ToolRegistry 升级为带 metadata 的工具注册与候选工具选择

### 4.1 目标

当前工具系统已经可用，但它仍然更像“工具列表”。  
更高质量的设计应该让工具变成“可描述、可筛选、可排序、可限制的对象”。

### 4.2 每个工具需要哪些 metadata

建议每个工具都至少包含这些字段：

```json
{
  "name": "read_file_window",
  "description": "读取文件的指定行窗口",
  "category": "file_read",
  "input_schema": "...",
  "risk_level": "low",
  "side_effect": false,
  "requires_approval": false,
  "runtime_scope": "workdir",
  "stage": ["inspect", "edit", "debug"]
}
```

### 4.3 工具候选选择流程

建议工具选择分四步：

#### 第一步：静态注册
所有工具先注册到 ToolRegistry，并附带 metadata。

#### 第二步：候选召回
根据当前任务阶段和上下文，只召回少量候选工具。

例如：

- inspect 阶段：`list_tree`、`inspect_project`、`search_text`
- edit 阶段：`read_file_window`、`search_symbol`、`apply_patch`
- verify 阶段：`run_tests`
- recover 阶段：`restore_checkpoint`

#### 第三步：排序
候选工具再按以下因素排序：

- 当前阶段是否匹配
- 风险等级
- 是否需要审批
- 参数是否容易构造
- 历史成功率

#### 第四步：runtime 限制
即使模型输出了未授权工具，runtime 也必须拒绝。

### 4.4 风险分级建议

建议继续保留三层风险逻辑：

- 低风险：自动执行
- 中风险：用户确认
- 高风险：默认拒绝，危险模式才允许

例如：

#### 低风险

- `list_tree`
- `inspect_project`
- `read_file_window`
- `search_text`
- `search_symbol`
- `find_definition`
- `find_references`
- `run_tests`

#### 中风险

- `write_file`
- `apply_patch`
- 一部分构建工具或未知命令

#### 高风险

- 删除
- 路径逃逸
- 关机
- 格式化
- 复杂 shell 链式命令

### 4.5 工具调用约束

建议增加这些约束：

- 批量 `tool_calls` 只允许只读工具
- 写工具必须经过路径安全检查
- 中风险工具必须有显式确认
- 高风险工具默认拒绝
- `run_command` 不能使用 shell 控制符

### 4.6 工具查询接口建议

建议在 ToolRegistry 外层增加一个轻量选择器：

```python
select_tools(stage, task, context)
rank_tools(candidates, task)
validate_tool_call(tool_name, args, stage)
```

这不是必须一开始就做成复杂检索系统，但至少要有“候选选择”这一步，而不是把所有工具一次性暴露给模型。

### 4.7 验收标准

可以通过以下方式验证工具系统是否升级成功：

- 模型不会看到所有工具，而只看到当前阶段需要的工具
- 不该出现的工具不会被执行
- 高风险工具会被阻止或要求确认
- 工具调用错误率明显下降
- 模型更容易找到正确的工具，而不是反复试错

---

## 六、建立小型 benchmark 套件和 metrics.json 汇总

### 5.1 目标

当前项目已经可以跑通任务，但还缺少系统化评估。  
benchmark 的目标是让我们知道：

- 任务是否真的完成
- 哪种改动最有效
- 哪一版 agent 更稳定
- 哪些地方还经常失败

### 5.2 benchmark 的组成

建议 benchmark 分三层。

#### 第一层：基础能力测试

验证工具和安全机制是否正常。

例如：

- 文件读取是否正确
- patch 是否正确
- 路径逃逸是否被拒绝
- 危险命令是否被拒绝
- 测试封装是否可执行
- diff 是否正确生成
- session 是否能恢复

#### 第二层：任务级 benchmark

准备一组固定任务，每个任务都有明确验收标准。

例如：

- Python 项目添加搜索功能
- Python 项目修复 bug
- C++ 算法题编译并通过样例
- 多轮会话中继续修改同一个功能
- 只读解释类问题

每个任务应当附带：

- 初始仓库
- 任务描述
- 目标文件
- 验收脚本
- 允许的工具范围

#### 第三层：过程质量指标

不仅看结果，还看过程。

### 5.3 指标建议

建议至少记录以下指标：

- `success_rate`
- `pass_at_1`
- `avg_steps`
- `avg_retries`
- `tool_error_rate`
- `unsafe_call_rate`
- `verification_rate`
- `recovery_success_rate`
- `latency`
- `context_size`

还可以加人工评分：

- 代码可读性
- 修改范围是否合理
- 报告是否清楚
- 解释是否基于真实证据

### 5.4 metrics.json 建议

每次 run 或 session 结束后，都写一个统一的 `metrics.json`。  
建议字段如下：

```json
{
  "success": true,
  "finished": true,
  "step_count": 12,
  "retry_count": 2,
  "replan_count": 1,
  "command_count": 4,
  "changed_files": ["todo.py", "test_todo.py"],
  "verification_status": "passed",
  "context_size": 18432,
  "tool_error_count": 1,
  "unsafe_call_count": 0,
  "recovery_used": false
}
```

### 5.5 benchmark runner 建议

建议单独加一个简单 benchmark runner，不必太复杂。它可以：

1. 读取 benchmark 任务列表
2. 逐个运行 agent
3. 收集每个任务的 metrics.json
4. 汇总成功率和平均步数
5. 输出总表

可以先只做本地文件版，不必上数据库。

### 5.6 对照实验建议

为了证明升级有效，建议做对照实验：

- 无状态压缩 vs 状态化 Context Manager
- 无 checkpoint vs checkpoint 恢复
- 无工具 metadata vs 工具候选选择
- 单次 run vs 多轮 session

这些对照实验能帮助你在面试中说明“为什么这次优化有价值”。

### 5.7 验收标准

benchmark 体系至少要满足以下条件：

- 能比较不同版本的成功率
- 能统计过程指标
- 能看到恢复能力是否真的有效
- 能把单次演示变成可量化评估

---

## 七、建议的实施顺序

建议按下面顺序实现。

### 第一步：checkpoint

先把状态保存和恢复打通。  
这是整个升级方案的底座。

### 第二步：状态化 Context Manager

在 checkpoint 之上做状态压缩和失效管理。

### 第三步：ToolRegistry metadata

让工具具备可描述、可筛选、可排序、可限制的能力。

### 第四步：benchmark 和 metrics

最后用 benchmark 证明改动有效。

---

## 八、最小落地版本

如果时间紧张，不必一步做到很复杂。可以先做一个最小可落地版本。

### Context Manager 最小版

- 保留任务、计划、diff、错误、验证结果
- turn summary 用结构化 JSON
- 文件窗口用 dirty 标记失效

### checkpoint 最小版

- 每个 turn 结束时保存一次 checkpoint
- 恢复时只恢复到最近 turn

### ToolRegistry 最小版

- 每个工具增加 metadata
- 只做阶段候选选择
- 不做复杂排序模型

### benchmark 最小版

- 先做 5 到 10 个固定任务
- 只统计 success、step_count、retry_count、verification_status
- 后续再补 context_size 和 recovery_success_rate

---

## 九、答辩时可以怎么说

可以这样概括这五项升级：

> 上下文压缩不是简单摘要，而是状态管理。我会把任务目标、验收标准、验证结果、修改文件和最近错误作为永久状态保留，把早期过程压缩成结构化 turn summary，并对旧文件窗口做失效判断。  
> 记忆机制不是简单保存聊天，而是按 Raw Log、Working Memory、Episodic Memory 和 Lesson Memory 分层管理。用户修正旧信息后，不删除历史，而是更新当前工作记忆和可见上下文。  
> 中断恢复不是重新执行，而是 checkpoint 驱动的续跑。系统会在每个动作后落盘，恢复时先校验 workdir 和 action_id，再从最近一致状态继续。  
> 工具设计不是暴露函数列表，而是带 metadata 的注册与选择。工具需要有类别、风险等级、作用范围和适用阶段，运行时再限制模型只能调用当前可用工具。  
> benchmark 不是只看最后是否跑通，而是要用固定任务集和指标体系评估成功率、步数、重试次数、恢复率和工具错误率。

---

## 十、结论

这五项升级的本质，不是让 agent 多几个功能，而是让它更像一个真正的工程系统。

- Memory 解决“模型记住什么、修正什么”
- Context Manager 解决“模型看什么”
- checkpoint 解决“中断后怎么继续”
- ToolRegistry 解决“模型能用什么”
- benchmark 解决“系统是否真的变好”

如果后续继续实现，这五项会把当前的基础版 coding agent 推进到更成熟、更可解释、更可评估的状态。
