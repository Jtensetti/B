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
  capacityPts: number;
  nextId: number;
}

interface DomRefs {
  metricsGrid: HTMLElement;
  capacityInput: HTMLInputElement;
  capacitySummaryText: HTMLSpanElement;
  capacityBadge: HTMLSpanElement;
  progressBar: HTMLDivElement;
  progressFill: HTMLDivElement;
  trackButtons: Map<TrackFilter, HTMLButtonElement>;
  chartContainer: HTMLDivElement;
  tasksContainer: HTMLDivElement;
}

const TRACK_FILTERS: readonly TrackFilter[] = ["All", "Backend", "Frontend", "Infra"];

const INITIAL_TASKS: SprintTask[] = [
  { id: 1, title: "OAuth PKCE Flow", track: "Backend", points: 8, assignee: "Ada", done: false },
  { id: 2, title: "BIR Web Lowerer", track: "Frontend", points: 8, assignee: "Linus", done: true },
  { id: 3, title: "WCAG Audit Pass", track: "Frontend", points: 5, assignee: "Grace", done: false },
  { id: 4, title: "SQLite Index Tune", track: "Infra", points: 5, assignee: "Linus", done: false },
  { id: 5, title: "Docs & Examples", track: "Infra", points: 3, assignee: "Ada", done: true },
];

const state: AppState = {
  tasks: INITIAL_TASKS.map((t) => ({ ...t })),
  selectedTrack: "All",
  capacityPts: 30,
  nextId: INITIAL_TASKS.length + 1,
};

let domRefs: DomRefs | null = null;

function getVisibleTasks(currentState: AppState): SprintTask[] {
  if (currentState.selectedTrack === "All") {
    return currentState.tasks;
  }
  return currentState.tasks.filter((task) => task.track === currentState.selectedTrack);
}

function sumPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + task.points, 0);
}

function sumCompletedPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => (task.done ? sum + task.points : sum), 0);
}

function adjustTaskPoints(taskId: number, delta: number): void {
  const task = state.tasks.find((item) => item.id === taskId);
  if (!task) {
    return;
  }
  task.points = Math.max(1, task.points + delta);
  render();
}

function toggleTaskDone(taskId: number): void {
  const task = state.tasks.find((item) => item.id === taskId);
  if (!task) {
    return;
  }
  task.done = !task.done;
  render();
}

function setTrackFilter(track: TrackFilter): void {
  state.selectedTrack = track;
  render();
}

function handleCapacityChange(rawValue: string): void {
  const trimmed = rawValue.trim();
  if (trimmed === "") {
    return;
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return;
  }
  state.capacityPts = Math.max(0, Math.round(parsed));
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

function createMetricCard(label: string, value: string): HTMLDivElement {
  const card = createEl("div", "metric-card");
  card.setAttribute("data-metric-label", label);

  const labelEl = createEl("span", "metric-label", label);
  const valueEl = createEl("strong", "metric-value", value);

  card.appendChild(labelEl);
  card.appendChild(valueEl);
  return card;
}

function createPointsBarChart(tasks: readonly SprintTask[]): SVGSVGElement {
  const svgNs = "http://www.w3.org/2000/svg";
  const width = 680;
  const rowHeight = 36;
  const paddingTop = 12;
  const paddingBottom = 12;
  const labelWidth = 170;
  const valueWidth = 44;
  const barAreaWidth = width - labelWidth - valueWidth - 16;
  const height = Math.max(60, paddingTop + paddingBottom + tasks.length * rowHeight);

  const svg = document.createElementNS(svgNs, "svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Points by Task");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "bar-chart");

  const maxPoints = tasks.reduce((max, t) => Math.max(max, t.points), 1);

  tasks.forEach((task, index) => {
    const y = paddingTop + index * rowHeight;
    const barHeight = 22;
    const barY = y + (rowHeight - barHeight) / 2;
    const barWidth = Math.max(8, Math.round((task.points / maxPoints) * barAreaWidth));

    const label = document.createElementNS(svgNs, "text");
    label.setAttribute("x", "0");
    label.setAttribute("y", String(barY + barHeight / 2 + 4));
    label.setAttribute("class", "chart-label");
    label.textContent = task.title;
    svg.appendChild(label);

    const rect = document.createElementNS(svgNs, "rect");
    rect.setAttribute("x", String(labelWidth));
    rect.setAttribute("y", String(barY));
    rect.setAttribute("width", String(barWidth));
    rect.setAttribute("height", String(barHeight));
    rect.setAttribute("rx", "4");
    rect.setAttribute("data-bar-label", task.title);
    rect.setAttribute("data-bar-value", String(task.points));
    rect.setAttribute("class", task.done ? "chart-bar chart-bar-done" : "chart-bar");
    svg.appendChild(rect);

    const valueText = document.createElementNS(svgNs, "text");
    valueText.setAttribute("x", String(labelWidth + barWidth + 8));
    valueText.setAttribute("y", String(barY + barHeight / 2 + 4));
    valueText.setAttribute("class", "chart-value");
    valueText.textContent = `${task.points} pts`;
    svg.appendChild(valueText);
  });

  return svg;
}

function trackBadgeClass(track: Track): string {
  switch (track) {
    case "Backend":
      return "badge badge-backend";
    case "Frontend":
      return "badge badge-frontend";
    case "Infra":
      return "badge badge-infra";
  }
}

function createTaskCard(task: SprintTask): HTMLElement {
  const card = createEl("article", task.done ? "task-card task-card-done" : "task-card");

  const header = createEl("div", "task-card-header");
  const title = createEl("h3", "task-title", task.title);
  const statusBadge = createEl(
    "span",
    task.done ? "badge badge-done" : "badge badge-open",
    task.done ? "Done" : "In Progress"
  );
  header.appendChild(title);
  header.appendChild(statusBadge);

  const meta = createEl("div", "task-meta");
  const trackBadge = createEl("span", trackBadgeClass(task.track), task.track);
  const assigneeSpan = createEl("span", undefined, `Assignee: ${task.assignee}`);
  const pointsSpan = createEl("span", "task-points", `${task.points} pts`);
  meta.appendChild(trackBadge);
  meta.appendChild(assigneeSpan);
  meta.appendChild(pointsSpan);

  const actions = createEl("div", "task-actions");

  const incBtn = createEl("button", "btn btn-sm", `+1 ${task.title}`);
  incBtn.type = "button";
  incBtn.addEventListener("click", () => adjustTaskPoints(task.id, 1));

  const decBtn = createEl("button", "btn btn-sm", `-1 ${task.title}`);
  decBtn.type = "button";
  decBtn.addEventListener("click", () => adjustTaskPoints(task.id, -1));

  const toggleBtn = createEl("button", "btn btn-sm", `Toggle ${task.title}`);
  toggleBtn.type = "button";
  toggleBtn.addEventListener("click", () => toggleTaskDone(task.id));

  actions.appendChild(incBtn);
  actions.appendChild(decBtn);
  actions.appendChild(toggleBtn);

  card.appendChild(header);
  card.appendChild(meta);
  card.appendChild(actions);

  return card;
}

function mount(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const shell = createEl("main", "app-shell");

  // Header
  const header = createEl("header", "app-header");
  const headingWrap = createEl("div");
  headingWrap.appendChild(createEl("h1", undefined, "Sprint Capacity Planner"));
  headingWrap.appendChild(
    createEl("p", "subtitle", "Plan story points, track progress, and balance engineering capacity.")
  );
  header.appendChild(headingWrap);
  shell.appendChild(header);

  // KPI metrics
  const metricsGrid = createEl("section", "metrics-grid");
  metricsGrid.setAttribute("aria-label", "Sprint KPI Metrics");
  shell.appendChild(metricsGrid);

  // Sprint capacity panel & load progress bar
  const capacityPanel = createEl("section", "capacity-panel");
  capacityPanel.setAttribute("aria-label", "Sprint Capacity Load");

  const capacityHeader = createEl("div", "capacity-header");

  const capacityControl = createEl("div", "capacity-control");
  const capacityLabel = createEl("label", "field-label", "Capacity pts");
  capacityLabel.htmlFor = "capacity-pts-input";
  const capacityInput = createEl("input", "number-input");
  capacityInput.id = "capacity-pts-input";
  capacityInput.type = "number";
  capacityInput.min = "0";
  capacityInput.step = "1";
  capacityInput.value = String(state.capacityPts);
  capacityInput.addEventListener("input", () => handleCapacityChange(capacityInput.value));
  capacityInput.addEventListener("change", () => handleCapacityChange(capacityInput.value));
  capacityControl.appendChild(capacityLabel);
  capacityControl.appendChild(capacityInput);

  const capacitySummary = createEl("div", "capacity-summary");
  const capacitySummaryText = createEl("span");
  const capacityBadge = createEl("span", "badge badge-done", "On Track");
  capacitySummary.appendChild(capacitySummaryText);
  capacitySummary.appendChild(capacityBadge);

  capacityHeader.appendChild(capacityControl);
  capacityHeader.appendChild(capacitySummary);
  capacityPanel.appendChild(capacityHeader);

  const progressBar = createEl("div", "progress-track");
  progressBar.setAttribute("role", "progressbar");
  progressBar.setAttribute("aria-label", "Sprint Load");
  progressBar.setAttribute("aria-valuemin", "0");
  const progressFill = createEl("div", "progress-fill");
  progressBar.appendChild(progressFill);
  capacityPanel.appendChild(progressBar);

  shell.appendChild(capacityPanel);

  // Controls bar (track filter)
  const controlsBar = createEl("section", "controls-bar");
  controlsBar.setAttribute("aria-label", "Sprint Controls");

  const filterGroup = createEl("div", "filter-group");
  filterGroup.appendChild(createEl("span", "filter-group-label", "Track:"));
  const trackButtons = new Map<TrackFilter, HTMLButtonElement>();
  for (const track of TRACK_FILTERS) {
    const btn = createEl("button", "btn", track);
    btn.type = "button";
    btn.addEventListener("click", () => setTrackFilter(track));
    trackButtons.set(track, btn);
    filterGroup.appendChild(btn);
  }
  controlsBar.appendChild(filterGroup);
  shell.appendChild(controlsBar);

  // Chart section
  const chartSection = createEl("section", "chart-section");
  chartSection.appendChild(createEl("h2", "section-heading", "Points by Task"));
  const chartContainer = createEl("div", "chart-container");
  chartSection.appendChild(chartContainer);
  shell.appendChild(chartSection);

  // Task cards section
  const tasksSection = createEl("section");
  tasksSection.appendChild(createEl("h2", "section-heading", "Sprint Tasks"));
  const tasksContainer = createEl("div");
  tasksSection.appendChild(tasksContainer);
  shell.appendChild(tasksSection);

  root.replaceChildren(shell);

  domRefs = {
    metricsGrid,
    capacityInput,
    capacitySummaryText,
    capacityBadge,
    progressBar,
    progressFill,
    trackButtons,
    chartContainer,
    tasksContainer,
  };

  render();
}

function render(): void {
  if (!domRefs) {
    return;
  }

  const visibleTasks = getVisibleTasks(state);
  const totalPoints = sumPoints(visibleTasks);
  const completedPoints = sumCompletedPoints(visibleTasks);
  const isOverCapacity = totalPoints > state.capacityPts;

  // Metrics
  domRefs.metricsGrid.replaceChildren(
    createMetricCard("Total Points", String(totalPoints)),
    createMetricCard("Completed Points", String(completedPoints))
  );

  // Capacity bar & badge
  if (document.activeElement !== domRefs.capacityInput) {
    domRefs.capacityInput.value = String(state.capacityPts);
  }
  domRefs.capacitySummaryText.textContent = `${totalPoints} / ${state.capacityPts} pts`;
  domRefs.capacityBadge.textContent = isOverCapacity ? "Over Capacity" : "On Track";
  domRefs.capacityBadge.className = isOverCapacity ? "badge badge-over" : "badge badge-done";

  domRefs.progressBar.setAttribute("aria-valuenow", String(totalPoints));
  domRefs.progressBar.setAttribute("aria-valuemax", String(state.capacityPts));
  const fillPct =
    state.capacityPts > 0
      ? Math.min(100, Math.round((totalPoints / state.capacityPts) * 100))
      : totalPoints > 0
        ? 100
        : 0;
  domRefs.progressFill.style.width = `${fillPct}%`;
  domRefs.progressFill.className = isOverCapacity
    ? "progress-fill progress-fill-over"
    : "progress-fill";

  // Track filter buttons
  for (const [track, btn] of domRefs.trackButtons.entries()) {
    const isActive = state.selectedTrack === track;
    btn.className = isActive ? "btn btn-active" : "btn";
    btn.setAttribute("aria-pressed", String(isActive));
  }

  // SVG bar chart
  domRefs.chartContainer.replaceChildren(createPointsBarChart(visibleTasks));

  // Task cards
  if (visibleTasks.length === 0) {
    domRefs.tasksContainer.replaceChildren(
      createEl("div", "empty-state", "No tasks match the current filter.")
    );
  } else {
    const taskList = createEl("div", "task-list");
    for (const task of visibleTasks) {
      taskList.appendChild(createTaskCard(task));
    }
    domRefs.tasksContainer.replaceChildren(taskList);
  }
}

mount();
