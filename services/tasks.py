from services.resource_ids import allocate_id


class TaskService:
    def __init__(self):
        self.tasks = []

    def list_tasks(self):
        return self.tasks

    def create_task(self, title, details=""):
        task = {"id": allocate_id(self, self.tasks, "task"), "title": title, "details": details,
                "status": "open", "owner": "user", "created_in_run": True}
        self.tasks.append(task)
        return task

    def update_task(self, task_id, title=None, details=None, status=None):
        task = next((item for item in self.tasks if item["id"] == task_id), None)
        if task is None:
            return None
        for name, value in (("title", title), ("details", details), ("status", status)):
            if value is not None:
                task[name] = value
        return task

    def complete_task(self, task_id):
        return self.update_task(task_id, status="completed")
