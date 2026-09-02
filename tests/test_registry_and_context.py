from minimascoder.core.state import AgentState
from minimascoder.tools.registry import ToolRegistry


def test_tool_registry_exposes_stage_catalog(tmp_path):
    registry = ToolRegistry(str(tmp_path))

    tools = registry.catalog(stage="engineer", task="修改代码并运行测试", limit=6)
    names = [item["name"] for item in tools]

    assert "read_file_window" in names
    assert "apply_patch" in names
    assert any(item["name"] == "apply_patch" and not item["read_only"] for item in tools)


def test_read_window_record_can_be_invalidated(tmp_path):
    state = AgentState(task="demo", source_repo=str(tmp_path), workdir=str(tmp_path))
    state.record_read_window("main.py", 1, 10, "old text", "abc")
    state.mark_changed("main.py")

    window = next(iter(state.read_windows.values()))
    assert isinstance(window, dict)
    assert window["dirty"] is True
