import json
from pathlib import Path

from minimascoder.agents.intent import IntentDecision, fallback_intent
from minimascoder.workflow.session_manager import SessionManager


def test_create_session_has_independent_workdir(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="修改 app.py")
    detail = manager.get_detail(session_dir)

    workdir = Path(detail["meta"]["workdir"])
    assert workdir.exists()
    assert workdir != source
    assert (workdir / "app.py").read_text(encoding="utf-8") == "value = 1\n"


def test_list_sessions_reads_session_json(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    manager.create_session(str(source), first_message="给项目添加搜索功能")

    sessions = manager.list_sessions()

    assert len(sessions) == 1
    assert sessions[0]["title"].startswith("给项目添加搜索功能")
    assert sessions[0]["last_verification_status"] == "not_verified"


def test_apply_session_copies_workdir_back_to_source(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="修改 app.py")
    detail = manager.get_detail(session_dir)
    workdir = Path(detail["meta"]["workdir"])
    (workdir / "app.py").write_text("value = 2\n", encoding="utf-8")

    manager.apply_session(session_dir)

    assert (source / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    updated = manager.get_detail(session_dir)["meta"]
    assert updated["status"] == "applied"
    assert updated["has_unapplied_changes"] is False


def test_fallback_intent_understands_basic_commands():
    assert fallback_intent("/apply").intent == "apply_request"
    assert fallback_intent("再运行测试").intent == "verification"
    assert fallback_intent("先别改，解释一下为什么").intent == "question"
    assert fallback_intent("把它改成支持正则").intent == "coding_task"


def test_status_command_does_not_call_llm(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="状态测试")
    reply = manager.handle_message(session_dir, "/status")

    assert reply.intent == "status_request"
    assert "AnswerAgent 调用失败" not in reply.message
    assert "turn_count: `1`" in reply.message


def test_status_turn_writes_checkpoint(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="状态测试")
    manager.handle_message(session_dir, "/status")

    checkpoint_path = session_dir / "checkpoints" / "latest.json"
    payload = json.loads(checkpoint_path.read_text(encoding="utf-8"))

    assert payload["turn"] == 1
    assert payload["reply"]["verification_status"] == "not_verified"


def test_question_turn_persists_collaboration_process(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="解释一下这段代码")

    monkeypatch.setattr(
        manager,
        "_classify_intent",
        lambda *args, **kwargs: IntentDecision("question", 1.0, "解释一下这段代码", "用户希望得到代码解释"),
    )
    monkeypatch.setattr(manager.answer_agent, "answer", lambda context: "这里是答案")

    reply = manager.handle_message(session_dir, "请解释一下这段代码")
    detail = manager.get_detail(session_dir)
    agent_messages = [item for item in detail["conversation"] if item["role"] == "agent"]

    assert reply.process.startswith("## 协作过程")
    assert agent_messages[-1]["process"].startswith("## 协作过程")
    assert "IntentAgent" in agent_messages[-1]["process"]


def test_detail_restores_missing_agent_bubble_from_turn_report(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="旧会话")
    turn_dir = session_dir / "turns" / "turn_001"
    turn_dir.mkdir(parents=True)
    (turn_dir / "final_report.md").write_text("# 报告\n\n## 结果\n\n- success: `False`\n- verification: `failed`\n", encoding="utf-8")
    (turn_dir / "metrics.json").write_text(
        '{"success": false, "verification_status": "failed", "changed_files": ["app.py"], "command_count": 1}',
        encoding="utf-8",
    )
    (turn_dir / "verification.json").write_text(
        '{"passed": false, "status": "failed", "reasons": ["pytest 失败"]}',
        encoding="utf-8",
    )
    manager._append_conversation(session_dir, 1, "user", "请修改代码")

    detail = manager.get_detail(session_dir)
    messages = detail["conversation"]

    assert [item["role"] for item in messages] == ["user", "agent"]
    assert "本轮任务已处理完成" in messages[1]["content"]
    assert messages[1]["restored"] is True
    assert messages[1]["process"].startswith("## 协作过程")
    assert "PlannerAgent" in messages[1]["process"]
    assert "EngineerAgent" in messages[1]["process"]


def test_answer_context_contains_changed_file_content(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "main.py").write_text("print('old')\n", encoding="utf-8")

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="请用 Python 写代码")
    meta = manager._require_meta(session_dir)
    workdir = Path(meta.workdir)

    # 模拟上一轮 coding task 已经在沙箱里生成了代码。
    (workdir / "main.py").write_text(
        "def solve():\n"
        "    n, k = map(int, input().split())\n"
        "    digits = input().strip()\n"
        "    return digits\n\n"
        "print(solve())\n",
        encoding="utf-8",
    )
    meta.changed_files = ["main.py"]
    meta.summary = "上一轮生成了 main.py。"

    turn_dir = session_dir / "turns" / "turn_001"
    turn_dir.mkdir(parents=True)
    (turn_dir / "final_report.md").write_text("本轮生成了 main.py，并运行了语法检查。\n", encoding="utf-8")
    (turn_dir / "turn_diff.patch").write_text(
        "diff --git a/main.py b/main.py\n"
        "--- a/main.py\n"
        "+++ b/main.py\n"
        "@@\n"
        "+def solve():\n",
        encoding="utf-8",
    )

    context = manager._answer_context(session_dir, meta, "解释一下你刚才生成的代码")

    assert context["relevant_files"][0]["path"] == "main.py"
    assert "def solve" in context["relevant_files"][0]["content"]
    assert context["latest_changed_file_snippets"][0]["path"] == "main.py"


def test_answer_context_can_find_file_by_function_name(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "tools.py").write_text(
        "def search_tasks(keyword):\n"
        "    return []\n",
        encoding="utf-8",
    )

    manager = SessionManager(sessions_root=tmp_path / "sessions")
    session_dir = manager.create_session(str(source), first_message="创建任务搜索功能")
    meta = manager._require_meta(session_dir)

    context = manager._answer_context(session_dir, meta, "search_tasks 这个函数是什么意思")

    assert context["relevant_files"][0]["path"] == "tools.py"
    assert "def search_tasks" in context["relevant_files"][0]["content"]
