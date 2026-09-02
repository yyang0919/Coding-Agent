from pathlib import Path

from minimascoder.tools.file_tools import (
    apply_patch,
    find_definition,
    find_references,
    read_file_window,
    restore_checkpoint,
    run_tests,
    search_symbol,
    search_text,
    write_file,
)


def test_read_window_and_patch(tmp_path):
    file_path = tmp_path / "hello.py"
    file_path.write_text("def hello():\n    return 'hi'\n", encoding="utf-8")

    result = read_file_window(str(tmp_path), "hello.py", 1, 2)
    assert result.ok
    assert "def hello" in result.output

    patched = apply_patch(str(tmp_path), "hello.py", "return 'hi'", "return 'hello'")
    assert patched.ok
    assert "hello" in file_path.read_text(encoding="utf-8")


def test_search_text(tmp_path):
    (tmp_path / "a.py").write_text("class TodoList:\n    pass\n", encoding="utf-8")
    result = search_text(str(tmp_path), "TodoList", ".")
    assert result.ok
    assert "a.py:1" in result.output


def test_write_file_creates_new_file(tmp_path):
    result = write_file(str(tmp_path), "new.txt", "hello")
    assert result.ok
    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "hello"


def test_symbol_tools_find_definition_and_references(tmp_path):
    (tmp_path / "a.py").write_text(
        "class TodoList:\n"
        "    def search_tasks(self, keyword):\n"
        "        return []\n",
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text(
        "from a import TodoList\n"
        "todo = TodoList()\n"
        "todo.search_tasks('milk')\n",
        encoding="utf-8",
    )

    found = search_symbol(str(tmp_path), "search_tasks")
    assert found.ok
    assert "a.py" in found.output

    definition = find_definition(str(tmp_path), "search_tasks")
    assert definition.ok
    assert "[def]" in definition.output

    references = find_references(str(tmp_path), "search_tasks")
    assert references.ok
    assert "b.py" in references.output


def test_run_tests_can_execute_command(tmp_path):
    (tmp_path / "hello.py").write_text("print('ok')\n", encoding="utf-8")

    result = run_tests(str(tmp_path), command="python -m compileall -q hello.py")

    assert result.ok
    assert "compileall" in result.data["command"]


def test_restore_checkpoint_returns_previous_state(tmp_path):
    file_path = tmp_path / "hello.py"
    file_path.write_text("value = 1\n", encoding="utf-8")

    modified = write_file(str(tmp_path), "hello.py", "value = 2\n")
    assert modified.ok
    assert file_path.read_text(encoding="utf-8") == "value = 2\n"

    restored = restore_checkpoint(str(tmp_path))
    assert restored.ok
    assert file_path.read_text(encoding="utf-8") == "value = 1\n"
