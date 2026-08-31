# MiniMAS Coder 项目完整讲解

这份文档的目标不是简单列出文件名，而是帮助你真正理解这个 coding agent 为什么这样设计、每个模块解决什么问题、它们之间如何配合，以及这些设计在答辩时为什么说得通。

你可以把 MiniMAS Coder 想象成一个小型软件开发团队：

- `PlannerAgent` 像项目经理，先把任务拆成步骤。
- `EngineerAgent` 像程序员，决定读哪些文件、改哪些代码、跑什么命令。
- `Runner` 像本地执行环境，真正运行测试、编译程序。
- `Verifier` 像质检员，不听模型自己说完成了，只看真实证据。
- `JudgeAgent` 像经验丰富的评审员，在 Verifier 失败后判断失败更像代码 bug、测试 bug、环境缺失还是证据不足。
- `Reporter` 像记录员，把每一步过程、修改内容和最终结果整理成报告。
- `IntentAgent` 像前台接待员，在多轮会话中先判断用户这句话是要改代码、问问题、跑测试，还是应用修改。
- `SessionManager` 像工作间管理员，为每个历史会话维护独立 sandbox，并保存对话、turn、累计 diff。
- `Orchestrator` 像总调度，负责让这些角色按顺序工作，并控制什么时候继续、什么时候返工、什么时候结束。

这个项目的重点不是“调用一次大模型生成代码”，而是让大模型在一个受控环境中多轮工作：它可以观察项目、提出动作、使用本地工具、根据失败信息修正代码，最后由系统根据真实运行结果判断是否完成。

## 1. 这个项目到底在做什么

MiniMAS Coder 是一个从零实现的轻量级编程智能体。用户输入一个编程任务，比如：

```text
请为 examples/todo_app 添加 search_tasks(keyword) 功能，
要求支持大小写不敏感搜索；补充 pytest 测试，并运行测试直到全部通过。
```

系统不会直接把这句话扔给模型然后让模型输出一大段代码。它会执行一套完整流程：

```text
1. 把目标项目复制到 sandbox 副本里
2. 扫描项目结构，生成文件树和代码索引
3. 让 PlannerAgent 制定计划
4. 让 EngineerAgent 根据上下文决定下一步动作
5. 本地工具真实读文件、写文件、运行命令
6. Verifier 根据 diff 和测试结果判断是否成功
7. 如果失败，把失败原因反馈给模型继续修
8. 最后生成 final_report.md 和 diff.patch
```

所以它是一个“能行动的 agent”，不是一个“代码文本生成器”。

## 2. 为什么不能只调用一次模型

如果只调用一次模型，让它直接生成代码，会有几个明显问题。

第一，模型不知道项目真实结构。比如它可能以为项目里有 `app.py`，但实际文件叫 `todo.py`。

第二，模型不知道已有代码风格。比如已有类叫 `TodoList`，已有方法叫 `add_task`、`list_tasks`，模型如果没读文件，很容易写出不匹配的接口。

第三，模型生成的代码不一定真的能跑。只有执行 `pytest` 或编译运行之后，才知道是否通过。

第四，模型容易“自信地说完成了”。但 coding agent 不能只相信模型的自述，必须有本地证据。

因此，本项目采用多轮闭环：

```text
观察项目 -> 修改代码 -> 运行验证 -> 根据错误返工 -> 再验证
```

这就是 coding agent 相比普通 LLM 代码生成的核心价值。

## 3. 总体架构

项目主流程可以概括为：

```text
用户任务
  |
  v
CLI / Web 页面
  |
  +-- 单次任务：直接进入 Orchestrator
  |
  +-- 多轮会话：进入 SessionManager
        |
        +-- IntentAgent 判断本轮意图
        +-- 问答类请求交给 AnswerAgent
        +-- 编程类请求交给 Orchestrator
  |
  v
Orchestrator 主控循环
  |
  +-- 创建 sandbox
  +-- 扫描 repo tree / repo map
  +-- 调用 PlannerAgent
  +-- 调用 EngineerAgent
  +-- 执行工具或命令
  +-- 调用 Verifier 判断
  +-- Verifier 失败时调用 JudgeAgent 分析失败原因
  +-- 调用 Reporter 输出结果
```

关键设计是：**大模型只负责决策，不直接操作文件和系统。**

模型输出的是类似这样的 JSON 动作：

```json
{"type":"tool_call","tool":"read_file_window","args":{"path":"todo.py","start":1,"end":120}}
```

真正读取文件的是本地 Python 代码。这样做的好处是边界清楚、安全可控、方便记录。

## 4. 目录结构说明

项目核心目录如下：

```text
minimascoder/
  cli.py                 命令行入口
  web_server.py          本地网页端后端
  static/index.html      网页端页面
  llm.py                 模型 API 客户端
  prompts.py             给模型的系统提示词
  protocol.py            解析模型输出的 JSON 动作
  state.py               保存 agent 运行状态的数据结构
  context.py             构造给模型看的上下文
  memory.py              保存成功经验
  session.py             管理多轮历史会话和独立 workdir
  orchestrator.py        主控循环
  verifier.py            判断任务是否真正完成

minimascoder/agents/
  planner.py             规划角色
  engineer.py            工程师角色
  intent.py              多轮会话意图判断角色
  answerer.py            解释和问答角色
  judge.py               失败验证原因判断角色

minimascoder/tools/
  registry.py            工具注册表
  file_tools.py          文件读取、搜索、修改
  repo_tools.py          项目扫描和代码索引
  shell_tools.py         本地命令执行

minimascoder/safety/
  path_guard.py          路径安全
  command_guard.py       命令安全

minimascoder/runtime/
  sandbox.py             创建副本和生成 diff
  logger.py              记录运行日志
  reporter.py            生成最终报告

examples/todo_app/       示例项目
tests/                   项目自身测试
runs/                    每次 agent 运行记录
memory/lessons.json      成功经验记忆
```

下面逐个解释这些模块。

## 5. CLI：命令行入口

文件：`minimascoder/cli.py`

它负责把用户在终端输入的命令转换成具体操作。

支持的命令主要有：

```powershell
python -m minimascoder doctor
python -m minimascoder llm-smoke
python -m minimascoder run "任务内容" --repo examples/todo_app
python -m minimascoder apply-run runs/run_xxx --yes
python -m minimascoder web
```

### 为什么需要 CLI

CLI 是最简单、最稳定的交互入口。即使没有网页端，agent 也能完整运行。它适合调试、录制终端演示，也适合评委快速复现。

### 具体例子

如果你运行：

```powershell
python -m minimascoder run "给 todo_app 添加搜索功能" --repo examples/todo_app
```

`cli.py` 会创建 `Orchestrator`，然后调用：

```text
agent.run(task, repo)
```

也就是说，CLI 本身不负责写代码，它只是把任务交给主控循环。

### doctor 的作用

`doctor` 用来检查环境，比如：

```text
OPENAI_API_KEY 是否设置
OPENAI_BASE_URL 是否正确
OPENAI_MODEL 是什么
pytest 是否可用
g++ 或 clang++ 是否可用
```

这个命令很实用，因为前面调试中我们确实遇到过模型名不可用、base url 少 `/v1`、C++ 编译器找不到等问题。

## 6. Web 页面：更适合真实使用和演示

文件：

```text
minimascoder/web_server.py
minimascoder/static/index.html
```

网页端启动方式：

```powershell
python -m minimascoder web
```

浏览器打开：

```text
http://127.0.0.1:8765
```

### 网页端做什么

网页端提供一个本地控制台：

1. 输入编程任务。
2. 输入目标项目路径。
3. 点击按钮启动 agent。
4. 查看执行时间线。
5. 查看报告、diff、日志、命令结果。
6. 预览 `workdir` 中修改后的文件。
7. 确认后把修改应用回原项目。

### 为什么需要网页端

终端虽然可靠，但不够直观。coding agent 的过程很多，包括规划、读文件、改代码、运行命令、失败返工、生成报告。如果只在终端里看，用户很难快速知道发生了什么。

网页端把这些信息可视化：

- 左侧是任务和历史运行。
- 中间是状态和执行时间线。
- 下方是报告、diff、日志和文件预览。
- 右侧是 workdir 文件和命令结果。

这对于最终视频演示很有价值。评委能很直观看到：agent 不是一次性生成文本，而是在一步步工作。

### 为什么不用 Flask 或 Vue

本项目使用 Python 标准库 `http.server` 和原生 HTML/JS，而没有使用 Flask、FastAPI、Vue、React。

原因有两个：

1. 项目重点是 coding agent，不是 Web 框架。
2. 标准库实现更轻，答辩时更容易说明，没有额外依赖。

网页只是交互层，真正的 agent 核心仍然是 `Orchestrator`。

## 7. LLMClient：模型调用层

文件：`minimascoder/llm.py`

这个模块负责和 OpenAI-compatible 模型接口通信。

它读取这些配置：

```env
OPENAI_API_KEY=你的 key
OPENAI_BASE_URL=https://api.xxx.com/v1
OPENAI_MODEL=模型名
OPENAI_TEMPERATURE=0
```

然后调用：

```text
/chat/completions
```

### 为什么单独封装 LLMClient

因为模型调用有很多细节：

1. `.env` 要读取。
2. API key 不能写死。
3. base url 有时需要补 `/v1`。
4. HTTP 错误要转成清楚的异常。
5. 不同 OpenAI-compatible 网关返回格式略有差异，需要兼容。

如果这些逻辑散落在 Planner 和 Engineer 里面，代码会很乱。封装成 `LLMClient` 后，其他模块只需要调用：

```text
llm.chat(system_prompt, user_prompt)
```

### 具体例子

之前你遇到过：

```text
Model "gpt-5" is not supported
```

这说明 key 和接口已经通了，但模型名不被网关支持。`LLMClient` 会把这个 HTTP 错误返回出来，方便定位。

也遇到过返回 HTML 页面的问题，这通常说明 base url 没有指向真正的 API 路径。现在代码会自动补 `/v1`，并在返回 HTML 时提示检查 `OPENAI_BASE_URL`。

## 8. prompts：给模型的行为规则

文件：`minimascoder/prompts.py`

这里保存了两个系统提示词：

```text
PLANNER_SYSTEM_PROMPT
ENGINEER_SYSTEM_PROMPT
```

### Planner 提示词

Planner 的提示词要求模型只制定计划，不要写代码、不要调用工具，并且必须输出 JSON。

这是为了让职责更清楚。规划阶段只回答：

```text
目标是什么
需要哪些步骤
可能修改哪些文件
用什么命令验证
验收标准是什么
```

### Engineer 提示词

Engineer 的提示词更具体，因为它要真的行动。

它被要求：

1. 只能输出一个 JSON 对象。
2. 修改代码前必须读取相关文件。
3. 优先使用 `apply_patch`。
4. `write_file` 只用于新文件或小文件。
5. 需要测试时使用 `run_command`。
6. 不允许用 `&&`、`|` 等 shell 控制符。
7. C++ 程序需要输入时使用 `stdin` 字段。
8. C++ 编译输出放在当前 workdir，不要写 `/tmp/main`。
9. 不能自己宣布任务成功，成功由 Verifier 判断。

### 为什么提示词这么严格

因为模型默认喜欢输出自然语言解释，比如“我已经完成了修改”。但本项目需要的是可执行动作。如果模型输出自然语言，本地程序不知道该执行什么。

所以我们强制它输出 JSON，例如：

```json
{"type":"run_command","command":"python -m pytest -q"}
```

这样 Orchestrator 才能稳定解析并执行。

## 9. protocol：模型动作协议

文件：`minimascoder/protocol.py`

模型虽然被要求输出 JSON，但程序仍然需要检查它输出的 JSON 是否合法。这个模块就是做这件事的。

支持的动作有五类：

```text
tool_call       调用一个工具
tool_calls      批量调用只读工具
run_command     运行命令
replan_request  请求重新规划
final           请求结束
```

### 具体例子

读取文件：

```json
{"type":"tool_call","tool":"read_file_window","args":{"path":"todo.py","start":1,"end":120}}
```

修改文件：

```json
{"type":"tool_call","tool":"apply_patch","args":{"path":"todo.py","old_text":"return self.tasks","new_text":"return list(self.tasks)"}}
```

运行 C++ 样例：

```json
{"type":"run_command","command":"./main","stdin":"4 2\n1231\n"}
```

### 为什么需要协议层

如果没有协议层，模型输出什么都可能被执行，会很危险也很不稳定。

协议层相当于一道格式门槛：

- 没有 `type`，拒绝。
- `tool_call` 没有 `tool` 或 `args`，拒绝。
- `run_command` 没有 `command`，拒绝。
- JSON 格式不合法，记录错误并重试。

这让 agent 的行为更像一个可控程序，而不是随意聊天。

## 10. state：Agent 的工作台

文件：`minimascoder/state.py`

这里定义了整个系统运行时要保存的数据。

最重要的是 `AgentState`。它像一张工作台，记录当前任务的一切：

```text
用户任务是什么
原项目在哪里
sandbox 在哪里
项目结构是什么
计划是什么
读过哪些文件
改过哪些文件
跑过哪些命令
最近错误是什么
验证是否通过
当前是否结束
```

### 为什么需要 AgentState

coding agent 是多轮运行的。第一轮可能读文件，第二轮修改代码，第三轮跑测试，第四轮根据错误继续修。

如果没有统一状态，系统就不知道：

- 模型已经读过什么。
- 哪些文件已经被修改。
- 最近一次测试为什么失败。
- 是否达到最大重试次数。
- 最终报告应该写什么。

### 具体例子

假设模型修改了 `todo.py`，系统会把它记录到：

```text
changed_files = ["todo.py"]
dirty_files = ["todo.py"]
```

`dirty_files` 的意思是：这个文件已经变了，之前读过的文件窗口可能过期了。下一轮构造上下文时，旧窗口会被排除，防止模型根据旧代码继续修改。

这是一个很实际的上下文管理细节。

## 11. context：上下文管理

文件：`minimascoder/context.py`

这个模块负责把 `AgentState` 整理成模型能理解的 Context Packet。

### 为什么不能把所有东西都塞给模型

如果每一轮都把完整项目、完整日志、完整文件内容全部发给模型，会有几个问题：

1. 上下文太长，成本高。
2. 模型会被无关信息干扰。
3. 大文件会挤掉真正重要的信息。
4. 历史错误太多时，模型容易混乱。

所以本项目只给模型当前最有用的信息。

### Context Packet 包含什么

给 Engineer 的上下文主要包括：

```text
task              用户任务
plan              当前计划
working_memory    当前状态摘要
repo_map          项目结构索引
read_windows      已读取且未过期的文件窗口
recent_events     最近几条事件
latest_error      最近错误
lessons           相关历史经验
tools             可用工具列表
constraints       操作约束
```

### 具体例子

如果测试失败，`latest_error` 可能是：

```text
pytest failed: AttributeError: TodoList has no attribute search_tasks
```

下一轮 Engineer 收到这个错误，就更容易知道应该去 `todo.py` 添加 `search_tasks` 方法，而不是盲目重写整个项目。

## 12. memory：经验记忆

文件：`minimascoder/memory.py`

这个模块保存成功任务的简单经验。

成功后会写入：

```text
memory/lessons.json
```

内容大致包括：

```text
任务类型
成功策略
用过的命令
修改文件类型
```

### 为什么需要这个模块

它不是主流程必须功能，但能体现 agentic memory 的思想：系统不只是每次从零开始，而是可以保存一些成功经验，后续任务根据关键词召回。

例如之前成功过 Python pytest 任务，后面遇到类似任务时，可以提示模型：

```text
先读代码和测试，再用 apply_patch 做最小修改，最后跑 python -m pytest -q
```

当前实现比较轻量，没有做向量数据库，因为项目目标是简单、可解释、容易答辩。

## 13. agents：两个 LLM 角色

目录：`minimascoder/agents/`

这里只有两个模型角色：

```text
PlannerAgent
EngineerAgent
```

### 为什么不是很多 agent

一开始你提到过 MAS，也就是 multi-agent system。这个项目确实有多角色思想，但没有堆很多 LLM agent。

原因是：coding agent 的重点是完成编程任务，而不是让多个模型互相讨论。角色太多会带来问题：

1. 每个 agent 都要消耗上下文和 token。
2. 多个模型串行讨论会变慢。
3. 中间信息传递容易丢失。
4. 错误可能层层放大。
5. 答辩时解释成本更高。

所以本项目只保留两个真正需要模型判断的角色：

- Planner 负责“怎么做”。
- Engineer 负责“下一步具体做什么”。

Runner、Verifier、Reporter 不需要大模型，它们更适合用确定性代码实现。

这就是一个更稳的轻量 MAS 设计。

## 14. PlannerAgent：先想清楚再动手

文件：`minimascoder/agents/planner.py`

PlannerAgent 的输入是 Planner Context Packet，输出是 Plan。

例如对于 todo_app 任务，它可能生成：

```json
{
  "goal": "为 TodoList 添加大小写不敏感搜索功能",
  "steps": [
    "读取 todo.py 和测试文件",
    "添加 search_tasks(keyword)",
    "补充 pytest 测试",
    "运行 python -m pytest -q"
  ],
  "target_files": ["todo.py", "test_todo.py"],
  "verification_command": "python -m pytest -q",
  "test_policy": "allow_add_tests",
  "acceptance_criteria": ["搜索大小写不敏感", "pytest 全部通过"]
}
```

### 为什么需要 Planner

没有 Planner 时，Engineer 可能直接改文件，容易漏掉测试或验证命令。

Planner 的作用是先建立一个任务框架：

- 目标是什么。
- 哪些文件可能相关。
- 需要什么验证。
- 成功标准是什么。

这能让后续行动更有方向。

## 15. EngineerAgent：真正决定下一步动作

文件：`minimascoder/agents/engineer.py`

EngineerAgent 每轮只输出一个动作。它不像普通聊天机器人那样一次性回答一大段，而是一步步工作。

例如一轮可能输出：

```json
{"type":"tool_call","tool":"read_file_window","args":{"path":"todo.py","start":1,"end":120}}
```

下一轮看到文件内容后，再输出：

```json
{"type":"tool_call","tool":"apply_patch","args":{"path":"todo.py","old_text":"...","new_text":"..."}}
```

修改后再输出：

```json
{"type":"run_command","command":"python -m pytest -q"}
```

### 为什么一步一步来

因为 coding agent 需要根据真实环境反馈行动。它不能假设文件内容，也不能假设测试会过。

这种“观察-行动-反馈”的循环更接近真实程序员工作方式：

```text
先看代码 -> 再改代码 -> 跑测试 -> 根据错误继续改
```

## 16. tools：本地工具系统

目录：`minimascoder/tools/`

模型不能直接读写你的硬盘，也不能直接运行命令。它只能请求工具，工具由本地 Python 执行。

### ToolRegistry

文件：`minimascoder/tools/registry.py`

它像一个工具菜单，把工具名映射到具体函数：

```text
list_tree        -> repo_tools.list_tree
read_file_window -> file_tools.read_file_window
apply_patch      -> file_tools.apply_patch
write_file       -> file_tools.write_file
```

### 为什么需要工具注册表

如果模型说：

```json
{"tool":"read_file_window"}
```

Orchestrator 需要知道这个工具对应哪个 Python 函数。ToolRegistry 就是这层映射。

它也能拒绝未知工具。例如模型想调用 `delete_file`，但注册表里没有，就不会执行。

## 17. file_tools：文件读写工具

文件：`minimascoder/tools/file_tools.py`

### read_file_window

按行读取文件片段，而不是一次读完整文件。

例如：

```json
{"path":"todo.py","start":1,"end":120}
```

返回时会带行号：

```text
1: class TodoList:
2:     def __init__(self):
3:         self.tasks = []
```

### 为什么按窗口读取

如果项目文件很大，一次全部读给模型会浪费上下文。窗口读取能让模型只看需要的部分。

这也是一种 context engineering：控制模型看到的信息量和信息质量。

### apply_patch

`apply_patch` 用 `old_text -> new_text` 做局部替换。

它要求 `old_text` 在文件中只出现一次。如果出现多次，会拒绝修改。

### 为什么优先 apply_patch

因为它比整文件覆盖更安全。

比如只想改一个函数，如果直接 `write_file` 覆盖整个文件，模型可能不小心删掉其他代码。而 `apply_patch` 只改指定片段，更容易审查，也更适合生成 diff。

### write_file

`write_file` 适合创建新文件，例如新建 `main.cpp`。

但如果已有文件很大，它会拒绝覆盖，要求模型用 `apply_patch`。这是为了避免大文件被模型误删。

## 18. repo_tools：项目扫描工具

文件：`minimascoder/tools/repo_tools.py`

这个模块负责让 agent 在动手前先了解项目。

### list_tree

生成简洁文件树，例如：

```text
[F] todo.py
[F] test_todo.py
[D] C++
[F] C++/main.cpp
```

### build_repo_map

对 Python 文件，它使用 `ast` 提取类、函数、测试函数和 import。

例如：

```text
todo.py
  classes: TodoList
  functions: TodoList.add_task, TodoList.list_tasks

test_todo.py
  tests: test_add_task, test_list_tasks
```

### 为什么需要 repo map

文件树只告诉模型“有哪些文件”，repo map 进一步告诉模型“文件里大概有什么”。

比如用户说“添加搜索功能”，repo map 里有 `TodoList`，模型就能更快判断应该改 `todo.py`，而不是盲目搜索整个项目。

## 19. shell_tools：命令执行工具

文件：`minimascoder/tools/shell_tools.py`

这个模块负责运行本地命令，例如：

```text
python -m pytest -q
g++ -std=c++17 -O2 C++/main.cpp -o main
./main
```

### 为什么不用 shell=True

如果使用 `shell=True`，模型可能构造复杂命令，例如：

```text
pytest && del important_file
```

这很危险。

所以项目使用：

```text
subprocess.run(args, shell=False)
```

命令会先被拆成参数列表，然后再执行。

### stdin 的作用

C++ 竞赛题经常需要输入样例。以前模型可能生成：

```text
printf "4 2\n1231\n" | ./main
```

但管道 `|` 被安全规则禁止。现在改成：

```json
{"type":"run_command","command":"./main","stdin":"4 2\n1231\n"}
```

这样既能喂输入，又不需要开放 shell 管道。

## 20. safety：安全层

目录：`minimascoder/safety/`

安全层非常重要，因为 coding agent 会读写文件、执行命令。如果没有安全限制，模型一次错误动作就可能影响真实项目甚至系统。

### path_guard：路径安全

文件：`minimascoder/safety/path_guard.py`

它保证所有文件路径都在 `workdir` 里面。

比如允许：

```text
todo.py
C++/main.cpp
tests/test_app.py
```

拒绝：

```text
../.env
C:/Users/xxx/Desktop/secret.txt
```

### command_guard：命令安全

文件：`minimascoder/safety/command_guard.py`

命令安全层现在不是简单地“允许或禁止”，而是先对命令做风险分级，再根据用户是否授权决定是否执行。

分级策略如下：

```text
低风险命令：自动执行
中风险命令：需要用户显式确认
高风险命令：默认拒绝，只有开启危险模式才允许
```

低风险命令主要是编程任务中常见、可控、必要的命令，例如：

```text
python -m pytest -q
python script.py
pytest -q
git status / git diff / git log / git show
g++ main.cpp -o main
clang++ main.cpp -o main
./main
```

这些命令通常只是在 sandbox 中运行测试、编译代码、查看仓库状态，风险较低，所以可以自动执行。

中风险命令主要是可能安装依赖、访问网络、改变项目结构或执行不常见工具的命令，例如：

```text
python -m pip install pytest
npm install
cargo build
go test
make
cmake
未知命令
```

这些命令不一定危险，但会产生更大影响。例如 `pip install` 可能访问网络并改变本地 Python 环境，`npm install` 可能下载大量依赖。因此默认不自动执行，用户需要在命令行中添加：

```powershell
--allow-medium-commands
```

或者在网页端勾选“允许中风险命令”。

高风险命令主要是删除、格式化、关机、强制操作、路径逃逸或复杂 shell 控制，例如：

```text
rm
del
format
shutdown
reboot
diskpart
../secret.txt
C:/Users/xxx/file.txt
```

这些命令默认拒绝。只有用户明确添加：

```powershell
--dangerously-allow-high-risk-commands
```

或在网页端开启“危险模式”时，才会通过安全检查。这个参数名字故意写得很长，就是为了提醒用户它不应该被随便开启。

另外，`&&`、`|`、`>`、`<` 这类 shell 控制符仍然不建议使用。更好的方式是让模型把复杂命令拆成多条简单 `run_command`。例如不要写：

```text
g++ main.cpp -o main && ./main
```

而应该拆成：

```text
g++ main.cpp -o main
./main
```

如果程序需要标准输入，就使用 `stdin` 字段，而不是使用管道：

```json
{"type":"run_command","command":"./main","stdin":"4 2\n1231\n"}
```

### 设计合理性

这种分级设计比单纯白名单更合理。

第一，它保留了 agent 自动完成任务的能力。低风险的测试、编译、运行命令不需要每次打断用户。

第二，它给了用户选择权。像安装依赖、运行构建工具这类中风险命令，用户确认后可以执行，不会被系统一刀切拒绝。

第三，它仍然保护系统安全。删除文件、格式化磁盘、访问 sandbox 外路径等高风险行为默认不会执行，除非用户非常明确地开启危险模式。

所以当前策略不是“死板禁止”，而是：

```text
默认安全
必要命令自动执行
有影响的命令让用户确认
危险命令强提醒后才可能放行
```

## 21. sandbox：副本工作区

文件：`minimascoder/runtime/sandbox.py`

每次运行都会创建：

```text
runs/run_YYYYMMDD_HHMMSS/workdir
```

原项目会被复制到 `workdir`，agent 只修改这个副本。

### 为什么需要 sandbox

假设 agent 要修改一个真实项目。如果直接改原项目，一旦模型写错代码，用户的原文件就被破坏了。

sandbox 的好处是：

1. 原项目默认安全。
2. 每次运行都有完整现场。
3. 可以生成 diff 给用户确认。
4. 用户满意后再应用回原项目。

这也是专业 coding agent 常见的思路：先在隔离环境中尝试，再由用户决定是否接受修改。

## 22. verifier：验证器

文件：`minimascoder/verifier.py`

Verifier 是项目质量的关键。它不问模型“你完成了吗”，而是检查证据。

它主要检查：

1. 是否真的修改了文件。
2. 原项目和 workdir 是否有非空 diff。
3. 是否修改了敏感文件。
4. 是否违反测试保护策略。
5. 是否运行过验证命令。
6. 最近命令是否 returncode 为 0。
7. Python 测试任务是否运行了全量 pytest。
8. C/C++ 文件修改是否有成功编译证据。
9. C/C++ 样例任务是否有成功运行程序的证据。

### 为什么需要 Verifier

模型可能会说：

```text
代码已经实现完成。
```

但这句话没有任何证明力。真正有证明力的是：

```text
diff 非空
pytest returncode=0
g++ 编译 returncode=0
./main 样例运行 returncode=0
```

### 具体例子：为什么 pytest 不能证明 C++ 任务

之前你遇到过这种情况：

```text
g++ 编译失败
clang++ 编译失败
python -m pytest -q 成功
```

旧版 Verifier 只看最后一条命令成功，于是误判为成功。

现在已经修正：如果改了 `.cpp` 文件，就必须看到成功的 C++ 编译；如果任务包含输入输出样例，还要看到程序运行成功。这样就不会被无关 pytest 结果误导。

## 23. reporter：报告生成

文件：`minimascoder/runtime/reporter.py`

Reporter 在任务结束后生成：

```text
final_report.md
diff.patch
metrics.json
```

### final_report.md

这个文件适合人阅读，里面有：

1. 用户任务。
2. 是否成功。
3. 验证状态。
4. 运行目录和 workdir。
5. 计划摘要。
6. 修改文件列表。
7. 命令结果。
8. Verifier 判断理由。
9. diff 摘要。

### diff.patch

这个文件展示原项目和 workdir 的差异。

例如添加一个函数，会看到：

```diff
+    def search_tasks(self, keyword):
+        keyword = keyword.lower()
+        return [task for task in self.tasks if keyword in task.lower()]
```

### metrics.json

这个文件适合程序读取，网页端会用它展示运行状态：

```text
success
verification_status
changed_files
command_count
retry_count
```

## 24. logger：运行过程记录

文件：`minimascoder/runtime/logger.py`

它负责把每次运行的过程写下来。

常见文件有：

```text
events.jsonl
tool_calls.jsonl
command_results.jsonl
working_memory.json
planner_context_packet.json
latest_context_packet.json
state.json
```

### 为什么要记录这么多

因为 agent 的过程不是一步完成的。如果最后失败，必须能回答：

- 它读了哪些文件？
- 它写了哪些文件？
- 哪条命令失败了？
- 模型当时看到了什么上下文？
- Verifier 为什么不通过？

这些日志让项目可复盘、可调试、可答辩。

### 具体例子

如果 `events.jsonl` 里出现：

```text
tool_call read_file_window
tool_call apply_patch
run_command python -m pytest -q
verify_failed
```

你就能知道它已经改过代码，但测试失败了。

如果 `command_results.jsonl` 里出现：

```text
FileNotFoundError: g++
```

就说明不是代码逻辑失败，而是本地没有配置 C++ 编译器。

## 25. tests：项目自身测试

目录：`tests/`

测试不是给 agent 执行用户任务用的，而是保证 MiniMAS Coder 自己的核心模块可靠。

目前测试覆盖：

1. 文件窗口读取和 patch。
2. 文本搜索。
3. 新文件写入。
4. 路径逃逸防护。
5. 命令安全检查。
6. C++ 编译命令白名单。
7. stdin 输入支持。
8. repo map 符号提取。
9. Verifier 基本通过逻辑。
10. C++ diff 文本识别。
11. 防止 C++ 任务被 pytest 误判成功。

### 为什么项目自身也要有测试

因为 coding agent 本身也是软件。如果工具层有 bug，agent 生成得再好也会失败。

例如之前 `g++` 被安全层误拦，后来我们就加了测试，防止以后改代码时又把这个能力弄坏。

## 26. 一次 Python 任务的完整例子

任务：

```text
请为 examples/todo_app 添加 search_tasks(keyword) 功能，
要求支持大小写不敏感搜索；补充 pytest 测试，并运行测试直到全部通过。
```

可能流程如下：

### 第一步：创建 sandbox

```text
examples/todo_app
-> runs/run_xxx/workdir
```

### 第二步：扫描项目

得到：

```text
todo.py
test_todo.py
README.md
```

repo map 可能发现：

```text
TodoList.add_task
TodoList.list_tasks
test_add_task
test_list_tasks
```

### 第三步：Planner 计划

它判断需要改：

```text
todo.py
test_todo.py
```

验证命令：

```text
python -m pytest -q
```

### 第四步：Engineer 读文件

读取 `todo.py` 和 `test_todo.py`。

### 第五步：Engineer 修改代码

在 `TodoList` 中添加：

```python
def search_tasks(self, keyword):
    keyword = keyword.lower()
    return [task for task in self.tasks if keyword in task.lower()]
```

并补充测试：

```python
def test_search_tasks_case_insensitive():
    todo = TodoList()
    todo.add_task("Buy Milk")
    assert todo.search_tasks("milk") == ["Buy Milk"]
```

### 第六步：运行 pytest

```text
python -m pytest -q
```

如果 returncode 为 0，Verifier 判断通过。

### 第七步：生成报告

用户查看：

```text
final_report.md
diff.patch
```

满意后再应用修改。

## 27. 一次 C++ 任务的完整例子

任务：

```text
请用 C++ 完成数字串插入 K 个乘号，使乘积最大。
```

Engineer 可能会新建：

```text
C++/main.cpp
```

然后运行：

```text
g++ -std=c++17 -O2 C++/main.cpp -o main
```

再运行样例：

```json
{"type":"run_command","command":"./main","stdin":"4 2\n1231\n"}
```

Verifier 会检查：

```text
是否有 C++ 文件 diff
是否有成功 g++ 编译
是否有成功运行 ./main
```

如果你的电脑没有安装 `g++`，它会失败，这是合理的。因为没有编译器，就没有办法证明 C++ 代码真的能运行。

## 28. 为什么这个设计是合理的

### 28.1 角色少，但职责清楚

本项目没有堆很多 agent，而是只保留必要角色：

```text
PlannerAgent：负责计划
EngineerAgent：负责行动决策
Runner：负责本地执行
Verifier：负责判断完成
Reporter：负责记录结果
```

这样既体现多角色协作，又不会让系统变得过度复杂。

### 28.2 模型不直接执行危险操作

模型只能输出 JSON 动作，本地程序决定是否执行。

这比让模型自由输出 shell 命令安全得多。

### 28.3 sandbox 保护原项目

所有修改先发生在副本中，用户确认后再写回。

这符合真实工具设计：先试改，再审查，再接受。

### 28.4 上下文不是简单截断

项目没有在超长时直接砍掉历史，而是构造 Context Packet：

```text
当前任务
当前计划
工作记忆
项目索引
文件窗口
最近事件
最近错误
相关经验
```

这比简单截断更合理，因为模型看到的是“当前最有用的信息”。

### 28.5 Verifier 保证结果可信

模型说完成不算完成，真实验证通过才算完成。

这让项目更像 coding agent，而不是聊天机器人。

## 29. 当前能力边界

已经具备：

1. Python 项目修改和 pytest 验证。
2. C/C++ 文件生成、编译命令、安全检查和 stdin 运行。
3. sandbox 保护。
4. diff 和报告生成。
5. 网页端可视化。
6. 运行过程完整记录。
7. 基础上下文管理和经验记忆。

仍可继续增强：

1. 自动从题面中提取多个样例并逐个运行。
2. 自动比较程序输出和 expected output。
3. 对 JavaScript、Java、C++ 做更深入的 repo map。
4. 更精细地应用 diff，而不是复制 workdir 文件。
5. 让 Verifier 根据任务类型自动生成更严格的验证策略。

## 30. 答辩时可以怎么讲

可以这样介绍：

MiniMAS Coder 是我从零实现的轻量级 coding agent。它没有使用现成 agent 框架，而是自己实现了主控循环、上下文管理、工具协议、本地工具执行、安全控制、验证器和报告生成。用户输入任务后，系统先把目标项目复制到 sandbox，然后扫描项目结构，由 PlannerAgent 生成计划，由 EngineerAgent 通过 JSON 动作请求读文件、修改代码和运行命令。所有动作都由 Orchestrator 调度，本地工具真实执行。系统不会相信模型自己说完成，而是由 Verifier 根据 diff、命令返回码、测试结果和语言相关证据判断任务是否真正完成。项目还提供网页端，可以直观看到执行时间线、报告、diff 和修改文件。

如果评委问为什么不用很多 agent，可以回答：

这里采用的是轻量多角色设计，而不是堆叠很多模型 agent。因为 coding agent 的重点是可靠完成编程任务。Planner 和 Engineer 需要模型推理，Runner、Verifier、Reporter 更适合用确定性代码实现。这样职责清楚、可控性更强、错误更容易定位。

如果评委问为什么要 sandbox，可以回答：

因为 coding agent 会真实写文件。如果直接修改原项目，一旦模型误改就会破坏用户代码。sandbox 让所有修改先发生在副本中，用户可以通过 diff 审查，确认后再应用回原项目。

如果评委问为什么要 Verifier，可以回答：

因为模型的自然语言承诺不可靠。一个 coding agent 必须有真实证据，比如测试 returncode、编译结果、样例运行结果和非空 diff。Verifier 的作用就是把“模型说完成”变成“系统有证据证明完成”。
