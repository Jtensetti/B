from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Task:
    title: str
    pts: int
    done: bool


def mark_done(tasks: list[Task], title: str) -> list[Task]:
    return [
        replace(task, done=True) if task.title == title else task
        for task in tasks
    ]


def main() -> None:
    tasks: list[Task] = [
        Task("API", 5, False),
        Task("UI", 3, True),
        Task("DB", 8, False),
    ]
    updated = mark_done(tasks, "API")
    done_pts = sum(task.pts for task in updated if task.done)
    open_count = sum(1 for task in updated if not task.done)
    print(done_pts)
    print(open_count)


if __name__ == "__main__":
    main()
