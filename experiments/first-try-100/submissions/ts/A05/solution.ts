interface Task {
  readonly title: string;
  readonly pts: number;
  readonly done: boolean;
}

function markDone(tasks: readonly Task[], title: string): readonly Task[] {
  return tasks.map((task) =>
    task.title === title ? { ...task, done: true } : task
  );
}

const initialTasks: readonly Task[] = [
  { title: "API", pts: 5, done: false },
  { title: "UI", pts: 3, done: true },
  { title: "DB", pts: 8, done: false },
];

const updatedTasks = markDone(initialTasks, "API");

const donePoints = updatedTasks
  .filter((task) => task.done)
  .reduce((sum, task) => sum + task.pts, 0);

const openCount = updatedTasks.filter((task) => !task.done).length;

console.log(donePoints);
console.log(openCount);
