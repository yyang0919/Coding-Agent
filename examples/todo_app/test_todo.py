from todo import TodoList


def test_add_task():
    todo = TodoList()
    todo.add_task("Buy milk")
    assert todo.list_tasks() == [{"text": "Buy milk", "done": False}]


def test_mark_done():
    todo = TodoList()
    todo.add_task("Read book")
    todo.mark_done(0)
    assert todo.list_tasks()[0]["done"] is True


def test_remove_task():
    todo = TodoList()
    todo.add_task("Write report")
    removed = todo.remove_task(0)
    assert removed["text"] == "Write report"
    assert todo.list_tasks() == []
