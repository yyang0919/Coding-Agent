# MiniMAS Coder 完整技术文档

## 一、项目定位

MiniMAS Coder 是一个从零实现的轻量级编程智能体。它的目标是让大语言模型不仅能回答编程问题，还能在本地项目中完成较完整的开发流程。用户给出任务后，系统可以扫描项目，制定计划，读取文件，修改代码，执行命令，检查结果，并生成报告。

这个项目没有使用 LangChain、LlamaIndex、AutoGen、CrewAI 等现成 agent 框架。项目中的主控循环、工具协议、本地工具执行、上下文管理、会话管理、安全检查、验证逻辑和报告生成，都是用普通 Python 代码实现的。这一点符合题目要求，也让项目更容易解释和维护。

项目的核心思想是让模型负责推理和决策，让本地程序负责执行和约束。模型不会直接操作文件系统，也不会直接运行系统命令。模型只能输出结构化动作，本地 Python 程序再判断这个动作是否合法，是否安全，是否可以执行。

## 二、整体工作流程

MiniMAS Coder 支持两种主要使用方式。第一种是单次任务模式，用户输入一个编程任务，系统创建一次运行记录，完成任务后结束。第二种是多轮会话模式，用户可以围绕同一个项目连续提问、修改、验证和应用结果。

单次任务模式的流程如下。

```text
用户输入任务
创建运行目录
复制原项目到 workdir
扫描项目结构
PlannerAgent 制定计划
EngineerAgent 输出下一步动作
本地工具执行读写文件或命令
Verifier 检查真实结果
失败时继续反馈和重试
生成报告和 diff
```

多轮会话模式的流程如下。

```text
创建或恢复 session
读取 session 元信息和历史记录
用户输入一轮消息
IntentAgent 判断本轮意图
如果是编程任务，则调用 Orchestrator
如果是解释问题，则调用 AnswerAgent
如果是验证请求，则直接运行验证命令
如果是状态请求，则读取本地状态并返回
保存本轮 turn 记录
更新 session 累计 diff
```

这两个流程共享底层的工具系统、安全系统、模型调用层和验证器。这样既保留了简单的单次运行能力，也提供了更接近真实开发场景的多轮交互能力。

## 三、项目目录结构

项目核心代码位于 minimascoder 目录中。

```text
minimascoder
  cli.py
  web_server.py
  static/index.html
  llm.py
  prompts.py
  protocol.py
  state.py
  context.py
  memory.py
  orchestrator.py
  verifier.py
  session.py
  agents
  tools
  safety
  runtime
```

其中 cli.py 是命令行入口。web_server.py 和 static/index.html 组成本地网页端。llm.py 负责调用模型接口。prompts.py 保存模型提示词。protocol.py 负责解析模型输出。state.py 保存运行状态。context.py 负责构造上下文。memory.py 保存简单经验记忆。orchestrator.py 是主控循环。verifier.py 判断任务是否完成。session.py 管理多轮会话。

agents 目录保存多个模型角色。tools 目录保存本地文件工具、项目扫描工具和命令执行工具。safety 目录保存路径安全和命令安全逻辑。runtime 目录保存沙箱、日志和报告相关逻辑。

## 四、命令行入口

命令行入口位于 minimascoder/cli.py。它负责接收用户输入的命令，并把命令分发到具体功能。

常用命令如下。

```powershell
python -m minimascoder doctor
python -m minimascoder llm-smoke
python -m minimascoder run 任务内容 --repo 项目路径
python -m minimascoder chat --repo 项目路径
python -m minimascoder sessions
python -m minimascoder apply-run runs/run_xxx --yes
python -m minimascoder apply-session sessions/session_xxx --yes
python -m minimascoder web
```

doctor 用来检查本地环境，包括 Python 路径、模型配置、pytest 是否安装、C++ 编译器是否可用。llm-smoke 用来检查模型接口是否能正常返回。run 用来执行单次编程任务。chat 用来进入多轮会话。sessions 用来列出历史会话。apply-run 和 apply-session 用来把沙箱中的修改写回原项目。web 用来启动网页端。

CLI 的作用不是直接完成编程任务，而是把用户请求转交给 Orchestrator 或 SessionManager。这样入口层保持简单，核心逻辑集中在专门模块中。

## 五、网页端

网页端由 minimascoder/web_server.py 和 minimascoder/static/index.html 实现。启动命令如下。

```powershell
python -m minimascoder web
```

启动后浏览器访问本地地址。

```text
http://127.0.0.1:8765
```

网页端提供两类能力。第一类是快速运行单次任务。用户输入任务和项目路径，点击运行后，系统在后台启动 Orchestrator。第二类是多轮会话。用户可以创建 session，继续历史 session，在同一个 workdir 中连续交流。

网页端会展示运行状态、历史任务、历史会话、报告、diff、命令结果、文件列表和文件内容。聊天区支持用户气泡和 AI 气泡。AI 气泡支持基础 Markdown 渲染，包括标题、列表、行内代码和代码块。代码块会根据代码行数控制高度，避免短代码出现过多空白。

web_server.py 使用 Python 标准库中的 ThreadingHTTPServer，没有引入额外 Web 框架。这样做可以降低依赖复杂度，并突出项目重点。网页端只是交互界面，真正的 coding agent 逻辑仍然在 Orchestrator 和 SessionManager 中。

## 六、模型调用层

模型调用层位于 minimascoder/llm.py。它实现了一个 OpenAI compatible Chat Completions 客户端。

它会从环境变量或 .env 文件中读取配置。

```text
OPENAI_API_KEY
OPENAI_BASE_URL
OPENAI_MODEL
OPENAI_TEMPERATURE
```

LLMClient 会自动处理 base url。如果用户填写的 OPENAI_BASE_URL 没有以 /v1 结尾，系统默认会补上 /v1。这样可以减少常见配置错误。

LLMClient 还负责处理模型返回格式。不同 OpenAI 兼容网关的返回结构可能略有差异。有的返回 choices，有的返回 output_text，有的接近 Responses API 的 output 结构。代码会尽量兼容这些格式。

如果模型调用失败，LLMClient 会抛出 LLMError，并给出较清楚的错误信息。例如模型名不存在会显示 HTTP 错误。网络权限失败时，如果出现 WinError 10013，系统会提示可能是 Windows 防火墙、代理、VPN、安全软件或旧网页进程限制了 python.exe 访问网络。

## 七、模型角色

项目中使用了多个模型角色，但没有把每个功能都交给模型。真正需要语言理解和推理的部分交给模型，确定性强的部分用本地代码实现。

PlannerAgent 位于 minimascoder/agents/planner.py。它负责根据任务和项目上下文制定计划。它输出 Plan，包括目标、步骤、可能修改的文件、验证命令、测试策略和验收标准。

EngineerAgent 位于 minimascoder/agents/engineer.py。它负责根据当前上下文输出下一步动作。动作必须是 JSON。它可以请求读取文件、搜索文本、修改文件、运行命令、请求重新规划或结束。

IntentAgent 位于 minimascoder/agents/intent.py。它用于多轮会话中判断用户本轮意图。用户可能是在要求改代码，也可能只是问问题，也可能要求运行测试或查看状态。IntentAgent 会结合会话摘要和最近对话判断意图，并生成更明确的 normalized_task。

AnswerAgent 位于 minimascoder/agents/answerer.py。它负责回答解释类问题，不修改文件，不运行命令。为了让它能解释真实代码，SessionManager 会给它提供 relevant_files、latest_turn_evidence 和 session_diff。这些内容来自当前 session 的 workdir、最近报告和 diff。

JudgeAgent 位于 minimascoder/agents/judge.py。它在 Verifier 失败后工作。Verifier 是硬规则判断，JudgeAgent 不会单独决定任务成功。它的作用是帮助判断失败更可能来自代码错误、测试错误、环境缺失还是证据不足，从而让下一轮返工更有方向。

这种角色划分比较克制。项目没有堆叠很多串行 agent，因为过多 agent 会增加成本、延迟和解释难度，也可能造成信息传递损失。当前设计保留了必要的模型角色，同时把执行、验证、安全和记录交给确定性代码。

## 八、提示词设计

提示词集中在 minimascoder/prompts.py。

PlannerAgent 的提示词要求模型只制定计划，不读写文件，不运行命令，并且必须输出合法 JSON。这样可以避免规划阶段越权执行动作。

EngineerAgent 的提示词更严格。它要求模型修改前先读取相关文件，优先使用 apply_patch，运行命令时使用 run_command，不使用 shell 控制符。对于 C++ 任务，它要求编译输出放在当前 workdir，不能使用绝对路径。对于缺少 C++ 编译器的环境，它要求模型说明无法本地验证，而不是反复尝试无效命令。

IntentAgent 的提示词要求模型判断多轮会话中的用户意图。它需要处理指代表达，例如继续、刚才那个、它。它还要识别用户是否明确表示先不要修改，只是想听解释。

AnswerAgent 的提示词要求模型基于真实上下文回答。如果 relevant_files 中包含代码，它不能说看不到代码，而应该围绕这些文件解释。

JudgeAgent 的提示词要求模型阅读硬证据后判断失败类型。它不能因为模型自己说完成就判断通过。成功仍然由 Verifier 控制。

这些提示词的共同目标是约束模型输出，让模型更像系统中的一个可控组件，而不是自由聊天者。

## 九、动作协议

动作协议位于 minimascoder/protocol.py。EngineerAgent 的输出必须被解析为 Action。

支持的动作类型包括 tool_call、tool_calls、run_command、replan_request 和 final。

tool_call 表示调用一个本地工具。tool_calls 表示批量调用多个只读工具。run_command 表示执行一条命令。replan_request 表示当前计划不适用，需要重新规划。final 表示模型认为可以结束。

协议层会检查 JSON 是否合法，也会检查必要字段是否存在。例如 tool_call 必须包含 tool 和 args。run_command 必须包含 command。未知动作类型会被拒绝并记录为解析错误。

协议层的意义在于把模型输出变成可验证的数据结构。如果模型输出普通自然语言，本地程序无法稳定执行。如果模型输出任意内容都被执行，系统也会变得危险。动作协议提供了明确边界。

## 十、运行状态

运行状态位于 minimascoder/state.py。核心数据结构是 AgentState。

AgentState 保存一次任务运行中的全部重要信息，包括任务内容、原项目路径、workdir 路径、项目结构、计划、已修改文件、已读取文件窗口、工具结果、命令结果、验证结果、最近错误、重试次数、事件记忆和经验记忆。

WorkingMemory 是当前状态快照。每一轮调用 EngineerAgent 之前，系统都会从 AgentState 刷新 WorkingMemory。它包含当前阶段、当前目标、当前计划步骤、修改过的文件、最近错误、验证状态和重试次数。

Event 用来记录过程事件。每次扫描项目、输出动作、调用工具、运行命令、验证失败或验证通过，都会追加事件。这些事件会写入日志，也会显示在网页端时间线中。

统一状态结构能保证多轮执行不丢信息。模型每一轮看到的是经过整理的 Context Packet，而不是杂乱的全部历史。

## 十一、上下文管理

上下文管理位于 minimascoder/context.py。它负责把 AgentState 整理成模型需要的 Context Packet。

PlannerAgent 的上下文包括任务、文件树、代码索引、本地环境、相关经验和约束。EngineerAgent 的上下文包括任务、计划、工作记忆、相关 repo map、已读取文件窗口、最近事件、最近命令结果、最近错误、本地环境、相关经验、可用工具和约束。

这种方式不是简单地把完整历史塞给模型，也不是超过长度就直接截断。系统会选择当前最有价值的信息。文件内容通过 read_file_window 按窗口提供。命令输出会被压缩。repo map 会限制数量。dirty_files 会让已经修改过的文件窗口失效，避免模型继续依赖旧代码。

例如模型先读取了 todo.py 的第 1 到 120 行，随后修改了 todo.py。此时之前读到的窗口可能已经过期。系统会把 todo.py 记录到 dirty_files，下一轮构造上下文时不会继续使用旧窗口。这能减少模型基于过期信息做决策的风险。

AnswerAgent 的上下文也做了增强。当用户问解释刚才代码时，SessionManager 会自动选择相关文件。选择依据包括用户问题中直接提到的文件名、问题中出现的函数名或变量名、本会话修改过的文件、最近 diff 中出现的文件，以及常见入口文件。然后系统读取这些文件内容，并控制长度。这样 AnswerAgent 可以基于真实代码解释，而不是只根据会话摘要泛泛回答。

## 十二、工具系统

工具系统位于 minimascoder/tools 目录。模型不能直接访问本地文件系统。它只能请求工具，由 ToolRegistry 分发给本地函数执行。

ToolRegistry 位于 minimascoder/tools/registry.py。它保存工具名和函数之间的映射。只读工具包括 list_tree、inspect_project、read_file_window、read_file 和 search_text。写工具包括 apply_patch 和 write_file。

当前工具集已经补充了更细的代码定位和恢复能力，包括 search_symbol、find_definition、find_references、run_tests 和 restore_checkpoint。这样 EngineerAgent 不只是能按字符串搜索文件，还能按符号定位定义和引用，也能直接调用封装过的测试命令，并在必要时回滚到最近的稳定 checkpoint。

file_tools.py 实现文件读取、搜索和修改。read_file_window 按行号读取文件窗口。read_file 只读取较小文件。search_text 在项目中搜索文本并返回路径和行号。apply_patch 使用 old_text 到 new_text 的方式做局部替换。write_file 用于创建新文件或覆盖很小的已有文件。

apply_patch 的设计很重要。它要求 old_text 在文件中只出现一次。如果 old_text 没找到，或者出现多次，工具会拒绝修改。这样可以避免模型把错误位置改掉。对于已有大文件，write_file 会拒绝覆盖，并提示使用 apply_patch。这能减少整文件覆盖带来的风险。

repo_tools.py 实现项目扫描。list_tree 生成简洁文件树。build_repo_map 会遍历项目文件。对于 Python 文件，它使用 ast 提取类、函数、测试函数和 import。inspect_project 会同时返回文件树和代码索引。

shell_tools.py 负责执行命令。它会先调用 command_guard 做安全检查，然后使用 subprocess.run 执行命令。命令执行使用 shell=False，这样可以避免复杂 shell 表达式带来的风险。它还会在 Windows 上把 python、python3、py 统一替换为当前解释器，避免调用到错误 Python 环境。

## 十三、安全设计

安全设计分为路径安全和命令安全。

路径安全位于 minimascoder/safety/path_guard.py。safe_path 会把用户提供的路径限制在 workdir 内。任何包含路径逃逸的访问都会被拒绝。敏感文件也会被拒绝，例如 .env、.pem、.key、.p12 和 .pfx 文件。

命令安全位于 minimascoder/safety/command_guard.py。命令不是简单允许或拒绝，而是先分为低风险、中风险和高风险。

低风险命令可以自动执行。典型例子包括 python -m pytest、python -m unittest、python -m compileall、pytest、只读 git 命令、g++、clang++ 和运行当前 workdir 中的 main 程序。这些命令通常是编程任务验证所必需的。

中风险命令需要用户确认。典型例子包括 pip、npm、pnpm、yarn、cargo、go、make、cmake 和未知命令。它们可能安装依赖、访问网络、执行构建脚本或改变工作区，因此默认不自动运行。用户可以通过 --allow-medium-commands 或网页端开关允许。

高风险命令默认拒绝。典型例子包括 rm、del、format、shutdown、reboot、diskpart，包含强制删除参数的命令，包含绝对路径或路径逃逸的命令，以及包含 shell 控制符的复杂命令。用户只有在明确开启 dangerously allow high risk commands 时才可能放行。

这种设计比固定白名单更灵活。常见测试和编译不需要反复打断用户。可能影响环境的命令需要确认。危险命令默认拒绝。它兼顾了自动化能力和安全边界。

## 十四、沙箱机制

沙箱机制位于 minimascoder/runtime/sandbox.py。单次任务运行时，系统会在 runs 目录下创建 run_xxx 目录，并把原项目复制到 workdir。多轮会话创建时，系统会在 sessions 目录下创建 session_xxx 目录，并把原项目复制到 session 的 workdir。

所有修改默认只发生在 workdir 中，不直接修改原项目。运行结束后，系统通过 make_diff 比较 source_repo 和 workdir，生成 diff.patch 或 session_diff.patch。用户确认后，才可以通过 apply-run 或 apply-session 把修改写回原项目。

沙箱机制的必要性很强。coding agent 会真实写文件。如果直接修改原项目，模型一次错误动作就可能破坏用户代码。沙箱让修改先发生在副本中，用户可以检查报告和 diff 后再决定是否接受。

## 十五、主控循环

主控循环位于 minimascoder/orchestrator.py。Orchestrator 是单次任务的核心调度器。

它的 run 方法支持两种用法。单次运行时，系统自动创建 run_dir 和 workdir。多轮 session 中，SessionManager 会传入已有 workdir，并设置 copy_repo 为 False，这样每一轮都在同一个会话沙箱中继续工作。

Orchestrator 的主要步骤如下。

```text
创建或接收 workdir
初始化 AgentState
写入任务和项目信息日志
扫描项目结构
调用 PlannerAgent 生成计划
进入 EngineerAgent 循环
解析 EngineerAgent 输出动作
执行工具或命令
更新状态和日志
运行 Verifier
失败时调用 JudgeAgent 辅助判断
根据重试次数决定继续或停止
生成最终报告
```

EngineerAgent 每次只输出一个动作。这样系统可以在每次动作后记录结果，并把真实反馈放回下一轮上下文。这个过程使 agent 能够根据实际文件内容和命令结果逐步修正，而不是一次性猜测完整答案。

如果 PlannerAgent 失败，系统会生成一个保守计划，保证仍有机会继续运行。如果 EngineerAgent 输出无法解析，系统会记录 parse_error 并继续下一步。如果模型调用严重失败，系统会停止当前任务，避免继续产生误导性动作。

## 十六、验证器

验证器位于 minimascoder/verifier.py。它用硬证据判断任务是否完成。

Verifier 主要检查以下内容。

```text
是否记录到文件修改
workdir 与 source_repo 是否有非空 diff
是否修改了敏感文件
是否违反测试保护策略
是否运行过验证命令
最近命令是否成功
如果任务要求 pytest，最近命令是否为全量 pytest
如果修改 C/C++ 文件，是否有成功编译证据
如果 C/C++ 任务包含样例，是否有成功运行可执行文件的证据
如果算法题包含输入输出样例，是否有带 stdin 的成功运行证据
```

Verifier 不相信模型的自然语言承诺。模型说完成并不等于任务完成。真正能证明任务完成的是 diff、returncode、命令输出、编译结果和样例运行结果。

例如一个 C++ 任务中，如果 g++ 和 clang++ 都没有成功运行，而 python -m pytest -q 返回 0，Verifier 仍然不能判断 C++ 代码完成。因为 pytest 的成功不能证明 C++ 程序编译通过。这个设计可以避免无关命令造成误判。

测试保护策略也很重要。默认情况下，如果任务没有要求补充测试，系统会保护已有测试文件，避免模型通过删除断言或削弱测试来让验证通过。如果用户任务明确要求补充测试，Planner 会把 test_policy 设置为 allow_add_tests，此时允许增加测试，但仍然会检查是否删除了测试断言。

## 十七、JudgeAgent

JudgeAgent 是 Verifier 的补充，不是替代。Verifier 失败后，系统会把任务、计划、修改文件、硬规则结论、命令结果、diff 和环境信息交给 JudgeAgent。JudgeAgent 返回失败类型和下一步建议。

失败类型包括 code_bug、test_bug、environment_missing、insufficient_evidence 和 passed_by_evidence。JudgeAgent 可以帮助系统区分不同失败原因。例如 FileNotFoundError 出现在 g++ 命令中，并且本机没有 g++，更可能是环境缺失。pytest 的 expected_output 明显错误时，更可能是测试问题。

JudgeAgent 不会单独把失败任务改判为成功。即使它认为可能已经满足要求，最终 success 仍然由 Verifier 控制。这保证了系统不会因为模型判断而忽略硬证据。

## 十八、多轮会话

多轮会话位于 minimascoder/session.py。SessionManager 负责创建、恢复、列出和处理 session。

每个 session 都有独立目录。

```text
sessions/session_xxx
  session.json
  workdir
  conversation.jsonl
  session_diff.patch
  turns
```

session.json 保存会话元信息，包括 session_id、title、source_repo、workdir、创建时间、更新时间、turn_count、status、has_unapplied_changes、last_verification_status、last_verification_command、changed_files 和 summary。

conversation.jsonl 保存用户和 agent 的对话记录。每一行都是一个 JSON 对象，包含时间、轮次、角色、内容和意图。

turns 目录保存每一轮的详细记录。每个 turn 可以包含 input.txt、intent.json、plan.json、events.jsonl、command_results.jsonl、verification.json、turn_diff.patch 和 final_report.md。

同一个 session 中的所有编程修改都发生在同一个 workdir 中。后续用户可以继续要求修改，也可以要求解释上一轮代码，还可以要求重新运行测试。不同 session 使用不同 workdir，因此互不影响。

SessionManager 处理一轮消息时，会先保存用户输入，再判断意图。明确的本地控制命令会直接识别，例如 /status、/test、/verify、/apply 和 /exit。其他自然语言输入会交给 IntentAgent。根据意图不同，系统选择不同处理方式。

coding_task 会调用 Orchestrator，在当前 session workdir 中执行一轮任务。question 会调用 AnswerAgent，只回答问题，不改文件。verification 会运行最近保存的验证命令。status_request 会返回当前会话状态。apply_request 不会直接写回，而是提示用户通过明确的 apply 操作确认。

## 十九、AnswerAgent 的上下文增强

AnswerAgent 的上下文增强是多轮体验中的重要部分。早期版本只把会话摘要、最近对话、修改文件名和项目摘要交给 AnswerAgent。这样当用户问解释刚才生成的代码时，模型可能知道上一轮改过文件，但看不到文件内容，于是只能泛泛解释。

现在 SessionManager 会构造更完整的回答证据包。这个证据包包含用户问题、会话状态、最近对话、最近几轮报告、最近 diff、session 累计 diff、相关文件内容和项目摘要。

相关文件的选择有明确顺序。首先选择用户问题中直接提到的文件。其次从问题中提取函数名、类名或变量名，并在 workdir 中搜索包含这些标识符的文件。然后加入本会话修改过的文件。接着加入最近 diff 中出现的文件。如果仍然没有候选文件，就补充 main.py、app.py、todo.py、test_main.py、test_todo.py 和 README.md 等常见文件。

读取文件时会控制长度。单个文件最多放入一定字符数，报告和 diff 也会做预览截断。这样既能让模型看到真实代码，又不会让上下文无节制增长。

这个设计让 AnswerAgent 能回答更具体的问题。例如用户问解释 solve 函数，系统会找到包含 solve 的文件，把真实代码放入上下文。模型就可以解释变量含义、循环范围、动态规划状态和返回结果，而不是说无法看到代码。

## 二十、日志和报告

日志模块位于 minimascoder/runtime/logger.py。Reporter 位于 minimascoder/runtime/reporter.py。

RunLogger 会写入 events.jsonl、tool_calls.jsonl、command_results.jsonl、working_memory.json、planner_context_packet.json、latest_context_packet.json 和 state.json。写入日志前会做简单脱敏，避免 api_key、token、secret、password 和 authorization 这类字段直接落盘。

Reporter 会生成 final_report.md、diff.patch 和 metrics.json。final_report.md 面向用户阅读，包含任务、结果、计划、修改文件、命令结果、Verifier 证据、Judge 判断和 diff 摘要。diff.patch 展示原项目和 workdir 的差异。metrics.json 面向程序读取，网页端会用它展示状态。

日志和报告让整个执行过程可复盘。任务失败时，用户可以查看是哪条命令失败、模型读过哪些文件、Verifier 为什么拒绝通过、JudgeAgent 给出什么建议。这个能力对调试和答辩都很重要。

## 二十一、网页 API

web_server.py 提供本地 JSON API。

常见接口包括 /api/health、/api/runs、/api/run、/api/job、/api/file、/api/sessions、/api/session、/api/session/file、/api/session/message、/api/session/apply 和 /api/apply。

/api/health 返回模型配置、API 地址、是否有 key、C++ 编译器路径、当前进程 PID 和 Python 路径。这个接口有助于排查网页端是否连接到旧进程。

/api/run 和 /api/session/message 会创建后台任务。后台任务通过线程执行，网页端定时轮询 /api/job。任务完成后，网页端再加载 run 详情或 session 详情，并更新报告、diff、聊天记录和文件列表。

这种设计避免了 HTTP 请求长时间阻塞。用户点击运行后，页面可以持续显示 running 状态，并在完成后自动刷新结果。

## 二十二、项目自身测试

tests 目录保存项目自身测试。它们不是给用户项目运行的测试，而是保证 MiniMAS Coder 自己的核心逻辑可靠。

test_file_tools.py 主要测试文件读取、搜索、写入和 patch。test_security.py 测试路径逃逸、敏感文件、命令风险分级和 stdin 命令执行。test_repo_and_verifier.py 测试 repo map、diff、Verifier 基本逻辑、C++ 证据检查和防止 pytest 误判 C++ 任务。test_session.py 测试 session 创建、历史列表、应用修改、意图兜底、状态命令、旧会话 AI 气泡恢复和 AnswerAgent 上下文增强。

这些测试说明项目不是只依赖手工演示，而是对关键基础设施做了可重复验证。

## 二十三、一次任务的具体执行示例

以 Python 项目添加搜索功能为例。用户输入任务后，系统先复制项目到 workdir。项目扫描发现 todo.py 和 test_todo.py。PlannerAgent 制定计划，认为需要修改 todo.py，补充 test_todo.py，并运行 python -m pytest -q。

随后 EngineerAgent 第一次动作可能是读取 todo.py。工具返回带行号的文件窗口。第二次动作可能是读取 test_todo.py。第三次动作可能是用 apply_patch 在 TodoList 中添加 search_tasks 方法。第四次动作可能是用 apply_patch 添加测试函数。第五次动作可能是运行 python -m pytest -q。

如果 pytest 返回 0，Verifier 检查到有非空 diff，有修改文件，有验证命令，最近命令成功，并且没有削弱测试，就判断任务通过。Reporter 生成报告和 diff。用户在网页端查看后，可以选择应用回原项目。

如果 pytest 失败，命令结果会进入上下文。EngineerAgent 下一轮能看到错误信息，并继续修改。这个过程会持续到验证通过、达到最大重试次数，或系统判断不适合继续自动重试。

## 二十四、一次多轮会话示例

用户创建 session 后，第一轮输入添加搜索功能。SessionManager 判断为 coding_task，调用 Orchestrator，在 session 的 workdir 中修改代码。完成后保存 turn_001，并更新 session_diff.patch。

第二轮用户输入解释刚才生成的代码。IntentAgent 判断为 question。SessionManager 不调用 EngineerAgent，也不执行写工具，而是构造 AnswerAgent 上下文。上下文中包含 main.py、test_main.py、最近报告和 diff。AnswerAgent 基于这些真实证据回答。

第三轮用户输入再运行一遍测试。IntentAgent 判断为 verification。系统使用最近验证命令，在当前 session workdir 中运行测试，并保存 turn_003。

第四轮用户确认写回原项目。系统要求明确的 apply 操作。确认后，SessionManager 把 workdir 中的结果复制回 source_repo，并更新 session 状态。

这个流程体现了真实 coding agent 的交互方式。用户不是每次重新描述完整任务，而是可以围绕同一个开发现场持续交流。

## 二十五、设计合理性

第一，项目把模型推理和本地执行分开。模型负责理解任务和提出动作，本地程序负责执行、记录和安全检查。这种分工能降低模型误操作的风险。

第二，项目使用沙箱保护原项目。所有修改先发生在 workdir 中，用户确认后才写回。这符合真实开发工具的安全要求。

第三，项目使用结构化动作协议。模型输出必须是 JSON，不能随意输出自然语言指令。这让系统可以稳定解析、执行和记录。

第四，项目没有简单截断上下文，而是构造 Context Packet。系统选择当前任务、计划、工作记忆、文件窗口、最近错误、命令结果、项目索引和经验记忆。这样可以提高上下文质量。

第五，项目使用硬证据验证。Verifier 依据 diff、命令返回码、测试结果和语言相关证据判断任务完成情况。JudgeAgent 只辅助分析失败原因，不替代硬规则。

第六，项目支持多轮会话。每个 session 都有独立 workdir 和历史记录。用户可以继续修改、提问、验证和应用结果。这个能力让项目从单次命令工具变成更完整的 coding agent。

第七，项目提供网页端。网页端能展示对话、报告、diff、文件和命令结果，更适合实际使用和视频演示。

## 二十六、当前能力边界

当前项目已经具备基础 coding agent 能力，尤其适合 Python 项目修改、pytest 验证、算法题代码生成、C/C++ 编译证据检查、多轮会话、网页展示、沙箱保护和报告生成。

但它仍然有边界。第一，repo map 目前对 Python 支持较好，对 C++、JavaScript、Java 的结构化解析还比较简单。第二，Verifier 对任务语义的理解仍然依赖规则和有限证据，不能完全替代人工审查。第三，apply-session 当前主要是复制 workdir 文件回原项目，还可以进一步升级为基于 diff 的精细应用。第四，网页端是本地轻量实现，适合演示和个人使用，不是多人协作平台。第五，自动样例提取和输出比对还有继续增强空间。

这些边界并不影响项目作为推免考核作品的完整性。相反，明确边界说明设计者理解系统能力和风险。

## 二十七、答辩说明建议

介绍项目时，可以先说明项目目标。MiniMAS Coder 是一个从零实现的轻量级编程智能体。它不依赖 agent 框架，而是自己实现模型调用、工具协议、本地执行、安全控制、上下文管理、验证闭环、多轮会话和网页端。

然后说明核心流程。用户输入任务后，系统把项目复制到 sandbox，扫描项目结构，由 PlannerAgent 生成计划，由 EngineerAgent 通过 JSON 动作请求读文件、改文件和运行命令。本地工具执行这些动作。Verifier 根据真实 diff 和命令结果判断是否完成。失败时系统把错误反馈给模型继续修正，并可由 JudgeAgent 辅助分析失败原因。

接着说明为什么这样设计。模型擅长理解任务和提出方案，但不应该直接操作系统。本地程序适合做安全检查、路径约束、命令执行和证据验证。沙箱保证原项目不被直接破坏。结构化协议保证模型动作可解析。Verifier 保证结果不是只靠模型自述。

最后说明多轮会话。真实 coding agent 不应该只支持一次性问答。MiniMAS Coder 为每个 session 保存独立 workdir、conversation、turn 记录和累计 diff。用户可以围绕同一个开发现场继续修改、解释代码、运行测试和应用修改。这让系统更接近真实开发助手。
