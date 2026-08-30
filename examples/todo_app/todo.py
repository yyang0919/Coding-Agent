class TodoList:
    """一个很小的待办事项列表，用来演示 coding agent 修改代码。"""

    def __init__(self):
        self.tasks = []

    def add_task(self, text):
        if not text:
            raise ValueError("task text cannot be empty")
        self.tasks.append({"text": text, "done": False})

    def remove_task(self, index):
        return self.tasks.pop(index)

    def mark_done(self, index):
        self.tasks[index]["done"] = True

    def list_tasks(self):
        return list(self.tasks)
