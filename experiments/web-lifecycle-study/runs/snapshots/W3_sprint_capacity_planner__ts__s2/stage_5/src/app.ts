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
  selectedAssignee: string;
  capacityPts: number;
  bufferPct: number;
  searchQuery: string;
  openOnly: boolean;
  darkMode: boolean;
}

interface DomRefs {
  filterButtons: Map<TrackFilter, HTMLButtonElement>;
  assigneeSelect: HTMLSelectElement;
  searchInput: HTMLInputElement;
  openOnlyCheckbox: HTMLInputElement;
  capacityInput: HTMLInputElement;
  bufferInput: HTMLInputElement;
  darkModeCheckbox: HTMLInputElement;
  capacitySummary: HTMLSpanElement;
  capacityBadge: HTMLSpanElement;
  progressBar: HTMLDivElement;
  progressFill: HTMLDivElement;
  metricsGrid: HTMLElement;
  chartContainer: HTMLDivElement;
  tasksHeading: HTMLHeadingElement;
  tasksListContainer: HTMLDivElement;
}

const TRACK_FILTERS: readonly TrackFilter[] = [
  "All",
  "Backend",
  "Frontend",
  "Infra",
];

const ASSIGNEE_OPTIONS: readonly string[] = ["All", "Ada", "Linus", "Grace"];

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
  selectedAssignee: "All",
  capacityPts: 30,
  bufferPct: 20,
  searchQuery: "",
  openOnly: false,
  darkMode: false,
};

let domRefs: DomRefs | null = null;

function getVisibleTasks(): SprintTask[] {
  const query = state.searchQuery.trim().toLowerCase();
  return state.tasks.filter((task) => {
    if (state.selectedTrack !== "All" && task.track !== state.selectedTrack) {
      return false;
    }
    if (
      state.selectedAssignee !== "All" &&
      task.assignee !== state.selectedAssignee
    ) {
      return false;
    }
    if (state.openOnly && task.done) {
      return false;
    }
    if (query !== "") {
      const matchesTitle = task.title.toLowerCase().includes(query);
      const matchesAssignee = task.assignee.toLowerCase().includes(query);
      if (!matchesTitle && !matchesAssignee) {
        return false;
      }
    }
    return true;
  });
}

function getTotalPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + task.points, 0);
}

function getCompletedPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + (task.done ? task.points : 0), 0);
}

function getRemainingPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + (!task.done ? task.points : 0), 0);
}

function getEffectiveCapacity(): number {
  return Math.trunc((state.capacityPts * (100 - state.bufferPct)) / 100);
}

function adjustTaskPoints(taskId: number, delta: number): void {
  const target = state.tasks.find((task) => task.id === taskId);
  if (!target) {
    return;
  }
  target.points = Math.max(1, target.points + delta);
  renderDynamic();
}

function toggleTaskDone(taskId: number): void {
  const target = state.tasks.find((task) => task.id === taskId);
  if (!target) {
    return;
  }
  target.done = !target.done;
  renderDynamic();
}

function setTrackFilter(track: TrackFilter): void {
  state.selectedTrack = track;
  renderDynamic();
}

function setAssigneeFilter(assignee: string): void {
  state.selectedAssignee = assignee;
  renderDynamic();
}

function setCapacityPoints(rawValue: string): void {
  const trimmed = rawValue.trim();
  if (trimmed === "") {
    return;
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return;
  }
  state.capacityPts = Math.max(0, Math.round(parsed));
  renderDynamic();
}

function setBufferPercent(rawValue: string): void {
  const trimmed = rawValue.trim();
  if (trimmed === "") {
    return;
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return;
  }
  state.bufferPct = Math.min(50, Math.max(0, Math.trunc(parsed)));
  renderDynamic();
}

function setSearchQuery(value: string): void {
  state.searchQuery = value;
  renderDynamic();
}

function setOpenOnly(checked: boolean): void {
  state.openOnly = checked;
  renderDynamic();
}

function applyTheme(): void {
  const theme = state.darkMode ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", theme);
  document.body.setAttribute("data-theme", theme);
}

function setDarkMode(checked: boolean): void {
  state.darkMode = checked;
  applyTheme();
}

function completeVisibleTasks(): void {
  const visible = getVisibleTasks();
  visible.forEach((task) => {
    task.done = true;
  });
  renderDynamic();
}

function resetSprint(): void {
  state.tasks = INITIAL_TASKS.map((task) => ({ ...task }));
  state.selectedTrack = "All";
  state.selectedAssignee = "All";
  state.searchQuery = "";
  state.openOnly = false;
  state.capacityPts = 30;
  state.bufferPct = 20;

  if (domRefs) {
    domRefs.assigneeSelect.value = state.selectedAssignee;
    domRefs.searchInput.value = state.searchQuery;
    domRefs.openOnlyCheckbox.checked = state.openOnly;
    domRefs.capacityInput.value = String(state.capacityPts);
    domRefs.bufferInput.value = String(state.bufferPct);
  }

  renderDynamic();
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

  const maxPoints = Math.max(1, ...tasks.map((task) => task.points));

  const axisLine = createSvgEl("line");
  axisLine.setAttribute("x1", String(labelWidth));
  axisLine.setAttribute("y1", String(topPadding - 6));
  axisLine.setAttribute("x2", String(labelWidth));
  axisLine.setAttribute("y2", String(svgHeight - bottomPadding + 6));
  axisLine.setAttribute("class", "chart-axis-line");
  svg.appendChild(axisLine);

  tasks.forEach((task, index) => {
    const y = topPadding + index * (barHeight + barGap);
    const width = Math.max(
      8,
      Math.round((task.points / maxPoints) * chartAreaWidth)
    );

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
    rect.setAttribute("class", task.done ? "chart-bar is-done" : "chart-bar");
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
  const trackBadge = createEl(
    "span",
    getTrackBadgeClass(task.track),
    task.track
  );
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

function renderDynamic(): void {
  if (!domRefs) {
    return;
  }

  const visibleTasks = getVisibleTasks();
  const totalPoints = getTotalPoints(visibleTasks);
  const completedPoints = getCompletedPoints(visibleTasks);
  const remainingPoints = getRemainingPoints(visibleTasks);
  const effectiveCapacity = getEffectiveCapacity();
  const isOverCapacity = totalPoints > effectiveCapacity;
  const loadPercent =
    effectiveCapacity > 0
      ? Math.min(100, Math.round((totalPoints / effectiveCapacity) * 100))
      : totalPoints > 0
        ? 100
        : 0;

  domRefs.filterButtons.forEach((btn, track) => {
    const isActive = state.selectedTrack === track;
    btn.className = isActive ? "btn-active" : "";
    btn.setAttribute("aria-pressed", String(isActive));
  });

  domRefs.capacitySummary.textContent = `Sprint Load: ${totalPoints} / ${effectiveCapacity} effective pts (${state.capacityPts} pts, ${state.bufferPct}% buffer)`;
  domRefs.capacityBadge.textContent = isOverCapacity
    ? "Over Capacity"
    : "On Track";
  domRefs.capacityBadge.className = isOverCapacity
    ? "badge badge-capacity-over"
    : "badge badge-capacity-ok";

  domRefs.progressBar.setAttribute("aria-valuenow", String(totalPoints));
  domRefs.progressBar.setAttribute("aria-valuemin", "0");
  domRefs.progressBar.setAttribute("aria-valuemax", String(effectiveCapacity));
  domRefs.progressFill.style.width = `${loadPercent}%`;
  domRefs.progressFill.className = isOverCapacity
    ? "progress-fill is-over"
    : "progress-fill";

  domRefs.metricsGrid.replaceChildren(
    createMetricCard("Total Points", String(totalPoints)),
    createMetricCard("Completed Points", String(completedPoints)),
    createMetricCard("Remaining Points", String(remainingPoints)),
    createMetricCard("Effective Capacity", String(effectiveCapacity))
  );

  domRefs.chartContainer.replaceChildren(renderBarChart(visibleTasks));

  domRefs.tasksHeading.textContent = `Sprint Tasks (${visibleTasks.length})`;
  if (visibleTasks.length === 0) {
    domRefs.tasksListContainer.replaceChildren(
      createEl("div", "empty-state", "No sprint tasks match the current filter.")
    );
  } else {
    const grid = createEl("div", "tasks-grid");
    visibleTasks.forEach((task) => {
      grid.appendChild(renderTaskCard(task));
    });
    domRefs.tasksListContainer.replaceChildren(grid);
  }
}

function initUI(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const shell = createEl("main", "planner-shell");

  const header = createEl("header", "planner-header");
  const titleWrap = createEl("div");
  titleWrap.append(
    createEl("h1", undefined, "Sprint Capacity Planner"),
    createEl(
      "p",
      "planner-subtitle",
      "Track engineering story points, completion status, and sprint load."
    )
  );

  const headerActions = createEl("div", "header-actions");

  const completeVisibleBtn = createEl("button", "btn-primary", "Complete Visible");
  completeVisibleBtn.type = "button";
  completeVisibleBtn.addEventListener("click", () => completeVisibleTasks());

  const resetSprintBtn = createEl("button", undefined, "Reset Sprint");
  resetSprintBtn.type = "button";
  resetSprintBtn.addEventListener("click", () => resetSprint());

  const darkModeLabel = createEl("label", "checkbox-field");
  darkModeLabel.htmlFor = "dark-mode-checkbox";
  const darkModeCheckbox = createEl("input");
  darkModeCheckbox.id = "dark-mode-checkbox";
  darkModeCheckbox.type = "checkbox";
  darkModeCheckbox.checked = state.darkMode;
  darkModeCheckbox.addEventListener("change", () =>
    setDarkMode(darkModeCheckbox.checked)
  );
  darkModeLabel.append(
    darkModeCheckbox,
    createEl("span", undefined, "Dark mode")
  );

  headerActions.append(completeVisibleBtn, resetSprintBtn, darkModeLabel);
  header.append(titleWrap, headerActions);

  const controlsBar = createEl("section", "controls-bar");
  controlsBar.setAttribute("aria-label", "Sprint filters and capacity controls");

  const filterGroup = createEl("div", "filter-group");
  filterGroup.appendChild(createEl("span", "filter-group-label", "Track:"));

  const filterButtons = new Map<TrackFilter, HTMLButtonElement>();
  TRACK_FILTERS.forEach((track) => {
    const btn = createEl("button", undefined, track);
    btn.type = "button";
    btn.addEventListener("click", () => setTrackFilter(track));
    filterButtons.set(track, btn);
    filterGroup.appendChild(btn);
  });

  const searchField = createEl("div", "input-field");
  const searchLabel = createEl("label", undefined, "Search tasks");
  searchLabel.htmlFor = "search-tasks-input";
  const searchInput = createEl("input");
  searchInput.id = "search-tasks-input";
  searchInput.type = "text";
  searchInput.placeholder = "Title or assignee...";
  searchInput.value = state.searchQuery;
  searchInput.addEventListener("input", () =>
    setSearchQuery(searchInput.value)
  );
  searchField.append(searchLabel, searchInput);

  const openOnlyLabel = createEl("label", "checkbox-field");
  openOnlyLabel.htmlFor = "open-only-checkbox";
  const openOnlyCheckbox = createEl("input");
  openOnlyCheckbox.id = "open-only-checkbox";
  openOnlyCheckbox.type = "checkbox";
  openOnlyCheckbox.checked = state.openOnly;
  openOnlyCheckbox.addEventListener("change", () =>
    setOpenOnly(openOnlyCheckbox.checked)
  );
  openOnlyLabel.append(
    openOnlyCheckbox,
    createEl("span", undefined, "Open only")
  );

  const assigneeField = createEl("div", "input-field");
  const assigneeLabel = createEl("label", undefined, "Assignee");
  assigneeLabel.htmlFor = "assignee-filter-select";
  const assigneeSelect = createEl("select");
  assigneeSelect.id = "assignee-filter-select";
  ASSIGNEE_OPTIONS.forEach((assignee) => {
    const option = createEl("option", undefined, assignee);
    option.value = assignee;
    assigneeSelect.appendChild(option);
  });
  assigneeSelect.value = state.selectedAssignee;
  assigneeSelect.addEventListener("change", () =>
    setAssigneeFilter(assigneeSelect.value)
  );
  assigneeField.append(assigneeLabel, assigneeSelect);

  const capacityField = createEl("div", "input-field");
  const capacityLabel = createEl("label", undefined, "Capacity pts");
  capacityLabel.htmlFor = "capacity-pts-input";
  const capacityInput = createEl("input");
  capacityInput.id = "capacity-pts-input";
  capacityInput.type = "number";
  capacityInput.min = "1";
  capacityInput.step = "1";
  capacityInput.value = String(state.capacityPts);
  capacityInput.addEventListener("input", () =>
    setCapacityPoints(capacityInput.value)
  );
  capacityInput.addEventListener("change", () =>
    setCapacityPoints(capacityInput.value)
  );
  capacityField.append(capacityLabel, capacityInput);

  const bufferField = createEl("div", "input-field");
  const bufferLabel = createEl("label", undefined, "Buffer %");
  bufferLabel.htmlFor = "buffer-pct-input";
  const bufferInput = createEl("input");
  bufferInput.id = "buffer-pct-input";
  bufferInput.type = "number";
  bufferInput.min = "0";
  bufferInput.max = "50";
  bufferInput.step = "1";
  bufferInput.value = String(state.bufferPct);
  bufferInput.addEventListener("input", () =>
    setBufferPercent(bufferInput.value)
  );
  bufferInput.addEventListener("change", () =>
    setBufferPercent(bufferInput.value)
  );
  bufferField.append(bufferLabel, bufferInput);

  controlsBar.append(
    filterGroup,
    assigneeField,
    searchField,
    openOnlyLabel,
    capacityField,
    bufferField
  );

  const capacityPanel = createEl("section", "capacity-panel");
  capacityPanel.setAttribute("aria-label", "Sprint load status");

  const capacityPanelHeader = createEl("div", "capacity-panel-header");
  const capacitySummary = createEl("span", "capacity-summary");
  const capacityBadge = createEl("span", "badge");
  capacityPanelHeader.append(capacitySummary, capacityBadge);

  const progressBar = createEl("div", "progress-track");
  progressBar.setAttribute("role", "progressbar");
  progressBar.setAttribute("aria-label", "Sprint Load");
  progressBar.setAttribute("aria-valuemin", "0");
  const progressFill = createEl("div", "progress-fill");
  progressBar.appendChild(progressFill);

  capacityPanel.append(capacityPanelHeader, progressBar);

  const metricsGrid = createEl("section", "metrics-grid");
  metricsGrid.setAttribute("aria-label", "Sprint metrics");

  const chartSection = createEl("section", "chart-section");
  chartSection.appendChild(createEl("h2", "section-title", "Points by Task"));
  const chartContainer = createEl("div", "chart-container");
  chartSection.appendChild(chartContainer);

  const tasksSection = createEl("section", "tasks-section");
  const tasksHeading = createEl("h2", "section-title");
  const tasksListContainer = createEl("div");
  tasksSection.append(tasksHeading, tasksListContainer);

  shell.append(
    header,
    controlsBar,
    capacityPanel,
    metricsGrid,
    chartSection,
    tasksSection
  );
  root.replaceChildren(shell);

  domRefs = {
    filterButtons,
    assigneeSelect,
    searchInput,
    openOnlyCheckbox,
    capacityInput,
    bufferInput,
    darkModeCheckbox,
    capacitySummary,
    capacityBadge,
    progressBar,
    progressFill,
    metricsGrid,
    chartContainer,
    tasksHeading,
    tasksListContainer,
  };

  applyTheme();
  renderDynamic();
}

document.addEventListener("DOMContentLoaded", () => {
  initUI();
});
