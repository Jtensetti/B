type Track = "Backend" | "Frontend" | "Infra";
type TrackFilter = "All" | Track;

interface SprintTask {
  id: number;
  title: string;
  track: Track;
  points: number;
  assignee: string;
  done: boolean;
}

interface AppState {
  tasks: SprintTask[];
  selectedTrack: TrackFilter;
}

const TRACK_FILTERS: readonly TrackFilter[] = [
  "All",
  "Backend",
  "Frontend",
  "Infra",
];

const INITIAL_TASKS: SprintTask[] = [
  {
    id: 1,
    title: "OAuth PKCE Flow",
    track: "Backend",
    points: 8,
    assignee: "Ada",
    done: false,
  },
  {
    id: 2,
    title: "BIR Web Lowerer",
    track: "Frontend",
    points: 8,
    assignee: "Linus",
    done: true,
  },
  {
    id: 3,
    title: "WCAG Audit Pass",
    track: "Frontend",
    points: 5,
    assignee: "Grace",
    done: false,
  },
  {
    id: 4,
    title: "SQLite Index Tune",
    track: "Infra",
    points: 5,
    assignee: "Linus",
    done: false,
  },
  {
    id: 5,
    title: "Docs & Examples",
    track: "Infra",
    points: 3,
    assignee: "Ada",
    done: true,
  },
];

const state: AppState = {
  tasks: INITIAL_TASKS.map((task) => ({ ...task })),
  selectedTrack: "All",
};

function getVisibleTasks(): SprintTask[] {
  if (state.selectedTrack === "All") {
    return state.tasks;
  }
  return state.tasks.filter((task) => task.track === state.selectedTrack);
}

function getTotalPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + task.points, 0);
}

function getCompletedPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + (task.done ? task.points : 0), 0);
}

function adjustTaskPoints(taskId: number, delta: number): void {
  const target = state.tasks.find((task) => task.id === taskId);
  if (!target) {
    return;
  }
  target.points = Math.max(1, target.points + delta);
  render();
}

function toggleTaskDone(taskId: number): void {
  const target = state.tasks.find((task) => task.id === taskId);
  if (!target) {
    return;
  }
  target.done = !target.done;
  render();
}

function setTrackFilter(track: TrackFilter): void {
  state.selectedTrack = track;
  render();
}

function createEl<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  textContent?: string
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (className) {
    el.className = className;
  }
  if (textContent !== undefined) {
    el.textContent = textContent;
  }
  return el;
}

function createSvgEl<K extends keyof SVGElementTagNameMap>(
  tag: K
): SVGElementTagNameMap[K] {
  return document.createElementNS("http://www.w3.org/2000/svg", tag);
}

function createMetricCard(label: string, value: string): HTMLDivElement {
  const card = createEl("div", "metric-card");
  card.setAttribute("data-metric-label", label);

  const labelSpan = createEl("span", "metric-label", label);
  const valueStrong = createEl("strong", "metric-value", value);

  card.append(labelSpan, valueStrong);
  return card;
}

function renderBarChart(tasks: readonly SprintTask[]): SVGSVGElement {
  const svgWidth = 760;
  const barHeight = 28;
  const barGap = 14;
  const labelWidth = 170;
  const valuePadding = 44;
  const topPadding = 16;
  const bottomPadding = 16;
  const chartAreaWidth = svgWidth - labelWidth - valuePadding - 16;
  const svgHeight = Math.max(
    80,
    topPadding +
      bottomPadding +
      tasks.length * barHeight +
      Math.max(0, tasks.length - 1) * barGap
  );

  const svg = createSvgEl("svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Points by Task");
  svg.setAttribute("viewBox", `0 0 ${svgWidth} ${svgHeight}`);
  svg.setAttribute("class", "bar-chart");

  const maxPoints = Math.max(
    1,
    ...tasks.map((task) => task.points)
  );

  const axisLine = createSvgEl("line");
  axisLine.setAttribute("x1", String(labelWidth));
  axisLine.setAttribute("y1", String(topPadding - 6));
  axisLine.setAttribute("x2", String(labelWidth));
  axisLine.setAttribute("y2", String(svgHeight - bottomPadding + 6));
  axisLine.setAttribute("class", "chart-axis-line");
  svg.appendChild(axisLine);

  tasks.forEach((task, index) => {
    const y = topPadding + index * (barHeight + barGap);
    const width = Math.max(8, Math.round((task.points / maxPoints) * chartAreaWidth));

    const labelText = createSvgEl("text");
    labelText.setAttribute("x", String(labelWidth - 10));
    labelText.setAttribute("y", String(y + barHeight / 2 + 4));
    labelText.setAttribute("text-anchor", "end");
    labelText.setAttribute("class", "chart-label");
    labelText.textContent = task.title;
    svg.appendChild(labelText);

    const rect = createSvgEl("rect");
    rect.setAttribute("x", String(labelWidth + 4));
    rect.setAttribute("y", String(y));
    rect.setAttribute("width", String(width));
    rect.setAttribute("height", String(barHeight));
    rect.setAttribute("rx", "4");
    rect.setAttribute("data-bar-label", task.title);
    rect.setAttribute("data-bar-value", String(task.points));
    rect.setAttribute(
      "class",
      task.done ? "chart-bar is-done" : "chart-bar"
    );
    svg.appendChild(rect);

    const valueText = createSvgEl("text");
    valueText.setAttribute("x", String(labelWidth + 4 + width + 8));
    valueText.setAttribute("y", String(y + barHeight / 2 + 4));
    valueText.setAttribute("class", "chart-value-label");
    valueText.textContent = `${task.points} pts`;
    svg.appendChild(valueText);
  });

  return svg;
}

function getTrackBadgeClass(track: Track): string {
  switch (track) {
    case "Backend":
      return "badge badge-track-backend";
    case "Frontend":
      return "badge badge-track-frontend";
    case "Infra":
      return "badge badge-track-infra";
  }
}

function renderTaskCard(task: SprintTask): HTMLElement {
  const card = createEl(
    "article",
    task.done ? "task-card task-done" : "task-card"
  );

  const header = createEl("div", "task-card-header");
  const title = createEl("h3", "task-title", task.title);

  const badges = createEl("div", "task-badges");
  const trackBadge = createEl("span", getTrackBadgeClass(task.track), task.track);
  const statusBadge = createEl(
    "span",
    task.done ? "badge badge-status-done" : "badge badge-status-open",
    task.done ? "Done" : "Open"
  );
  badges.append(trackBadge, statusBadge);
  header.append(title, badges);

  const meta = createEl("div", "task-meta");
  const assigneeSpan = createEl("span");
  assigneeSpan.append("Assignee: ", createEl("strong", undefined, task.assignee));

  const pointsSpan = createEl("span");
  pointsSpan.append("Points: ", createEl("strong", undefined, String(task.points)));

  meta.append(assigneeSpan, pointsSpan);

  const actions = createEl("div", "task-actions");

  const addBtn = createEl("button", undefined, `+1 ${task.title}`);
  addBtn.type = "button";
  addBtn.addEventListener("click", () => adjustTaskPoints(task.id, 1));

  const subBtn = createEl("button", undefined, `-1 ${task.title}`);
  subBtn.type = "button";
  subBtn.addEventListener("click", () => adjustTaskPoints(task.id, -1));

  const toggleBtn = createEl(
    "button",
    task.done ? "btn-primary" : undefined,
    `Toggle ${task.title}`
  );
  toggleBtn.type = "button";
  toggleBtn.addEventListener("click", () => toggleTaskDone(task.id));

  actions.append(addBtn, subBtn, toggleBtn);

  card.append(header, meta, actions);
  return card;
}

function render(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const visibleTasks = getVisibleTasks();
  const totalPoints = getTotalPoints(visibleTasks);
  const completedPoints = getCompletedPoints(visibleTasks);

  const shell = createEl("main", "planner-shell");

  const header = createEl("header", "planner-header");
  const titleWrap = createEl("div");
  titleWrap.append(
    createEl("h1", undefined, "Sprint Capacity Planner"),
    createEl(
      "p",
      "planner-subtitle",
      "Track engineering story points, completion status, and track balance."
    )
  );
  header.appendChild(titleWrap);

  const controlsBar = createEl("section", "controls-bar");
  controlsBar.setAttribute("aria-label", "Track filters");

  const filterGroup = createEl("div", "filter-group");
  filterGroup.appendChild(createEl("span", "filter-group-label", "Track:"));

  TRACK_FILTERS.forEach((track) => {
    const isActive = state.selectedTrack === track;
    const btn = createEl(
      "button",
      isActive ? "btn-active" : undefined,
      track
    );
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(isActive));
    btn.addEventListener("click", () => setTrackFilter(track));
    filterGroup.appendChild(btn);
  });

  controlsBar.appendChild(filterGroup);

  const metricsGrid = createEl("section", "metrics-grid");
  metricsGrid.setAttribute("aria-label", "Sprint metrics");
  metricsGrid.append(
    createMetricCard("Total Points", String(totalPoints)),
    createMetricCard("Completed Points", String(completedPoints))
  );

  const chartSection = createEl("section", "chart-section");
  chartSection.appendChild(createEl("h2", "section-title", "Points by Task"));
  const chartContainer = createEl("div", "chart-container");
  chartContainer.appendChild(renderBarChart(visibleTasks));
  chartSection.appendChild(chartContainer);

  const tasksSection = createEl("section", "tasks-section");
  tasksSection.appendChild(
    createEl("h2", "section-title", `Sprint Tasks (${visibleTasks.length})`)
  );

  if (visibleTasks.length === 0) {
    tasksSection.appendChild(
      createEl("div", "empty-state", "No sprint tasks match the current filter.")
    );
  } else {
    const grid = createEl("div", "tasks-grid");
    visibleTasks.forEach((task) => {
      grid.appendChild(renderTaskCard(task));
    });
    tasksSection.appendChild(grid);
  }

  shell.append(header, controlsBar, metricsGrid, chartSection, tasksSection);
  root.replaceChildren(shell);
}

document.addEventListener("DOMContentLoaded", () => {
  render();
});
