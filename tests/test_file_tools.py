from pathlib import Path

from minimascoder.tools.file_tools import apply_patch, read_file_window, search_text, write_file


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
