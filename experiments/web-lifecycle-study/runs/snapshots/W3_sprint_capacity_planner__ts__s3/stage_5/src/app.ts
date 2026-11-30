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
  searchQuery: string;
  openOnly: boolean;
  capacityPts: number;
  bufferPct: number;
  darkMode: boolean;
  nextId: number;
}

interface DomRefs {
  metricsGrid: HTMLElement;
  darkModeCheckbox: HTMLInputElement;
  capacityInput: HTMLInputElement;
  bufferInput: HTMLInputElement;
  capacitySummaryText: HTMLSpanElement;
  capacityBadge: HTMLSpanElement;
  progressBar: HTMLDivElement;
  progressFill: HTMLDivElement;
  trackButtons: Map<TrackFilter, HTMLButtonElement>;
  assigneeSelect: HTMLSelectElement;
  searchInput: HTMLInputElement;
  openOnlyCheckbox: HTMLInputElement;
  chartContainer: HTMLDivElement;
  tasksContainer: HTMLDivElement;
}

const TRACK_FILTERS: readonly TrackFilter[] = ["All", "Backend", "Frontend", "Infra"];
const ASSIGNEE_OPTIONS: readonly string[] = ["All", "Ada", "Linus", "Grace"];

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
  selectedAssignee: "All",
  searchQuery: "",
  openOnly: false,
  capacityPts: 30,
  bufferPct: 20,
  darkMode: false,
  nextId: INITIAL_TASKS.length + 1,
};

let domRefs: DomRefs | null = null;

function getVisibleTasks(currentState: AppState): SprintTask[] {
  const query = currentState.searchQuery.trim().toLowerCase();
  return currentState.tasks.filter((task) => {
    if (currentState.selectedTrack !== "All" && task.track !== currentState.selectedTrack) {
      return false;
    }
    if (
      currentState.selectedAssignee !== "All" &&
      task.assignee !== currentState.selectedAssignee
    ) {
      return false;
    }
    if (currentState.openOnly && task.done) {
      return false;
    }
    if (query.length > 0) {
      const matchesTitle = task.title.toLowerCase().includes(query);
      const matchesAssignee = task.assignee.toLowerCase().includes(query);
      if (!matchesTitle && !matchesAssignee) {
        return false;
      }
    }
    return true;
  });
}

function sumPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + task.points, 0);
}

function sumCompletedPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => (task.done ? sum + task.points : sum), 0);
}

function sumRemainingPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => (!task.done ? sum + task.points : sum), 0);
}

function computeEffectiveCapacity(capacity: number, bufferPct: number): number {
  const clampedBuffer = Math.min(50, Math.max(0, Math.trunc(bufferPct)));
  return Math.trunc((Math.max(0, capacity) * (100 - clampedBuffer)) / 100);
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

function handleAssigneeChange(assignee: string): void {
  state.selectedAssignee = assignee;
  render();
}

function handleSearchChange(query: string): void {
  state.searchQuery = query;
  render();
}

function handleOpenOnlyChange(checked: boolean): void {
  state.openOnly = checked;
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
  state.capacityPts = Math.max(0, Math.trunc(parsed));
  render();
}

function handleBufferChange(rawValue: string): void {
  const trimmed = rawValue.trim();
  if (trimmed === "") {
    return;
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return;
  }
  state.bufferPct = Math.min(50, Math.max(0, Math.trunc(parsed)));
  render();
}

function handleDarkModeChange(enabled: boolean): void {
  state.darkMode = enabled;
  render();
}

function completeVisibleTasks(): void {
  const visibleIds = new Set(getVisibleTasks(state).map((task) => task.id));
  for (const task of state.tasks) {
    if (visibleIds.has(task.id)) {
      task.done = true;
    }
  }
  render();
}

function resetSprint(): void {
  state.tasks = INITIAL_TASKS.map((t) => ({ ...t }));
  state.selectedTrack = "All";
  state.selectedAssignee = "All";
  state.searchQuery = "";
  state.openOnly = false;
  state.capacityPts = 30;
  state.bufferPct = 20;
  state.nextId = INITIAL_TASKS.length + 1;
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

  const headerActions = createEl("div", "header-actions");

  const darkModeGroup = createEl("div", "checkbox-control");
  const darkModeCheckbox = createEl("input", "checkbox-input");
  darkModeCheckbox.id = "dark-mode-checkbox";
  darkModeCheckbox.type = "checkbox";
  darkModeCheckbox.checked = state.darkMode;
  darkModeCheckbox.addEventListener("change", () =>
    handleDarkModeChange(darkModeCheckbox.checked)
  );
  const darkModeLabel = createEl("label", "field-label", "Dark mode");
  darkModeLabel.htmlFor = "dark-mode-checkbox";
  darkModeGroup.appendChild(darkModeCheckbox);
  darkModeGroup.appendChild(darkModeLabel);

  const completeVisibleBtn = createEl("button", "btn btn-primary", "Complete Visible");
  completeVisibleBtn.type = "button";
  completeVisibleBtn.addEventListener("click", () => completeVisibleTasks());

  const resetSprintBtn = createEl("button", "btn", "Reset Sprint");
  resetSprintBtn.type = "button";
  resetSprintBtn.addEventListener("click", () => resetSprint());

  headerActions.appendChild(darkModeGroup);
  headerActions.appendChild(completeVisibleBtn);
  headerActions.appendChild(resetSprintBtn);
  header.appendChild(headerActions);

  shell.appendChild(header);

  // KPI metrics
  const metricsGrid = createEl("section", "metrics-grid");
  metricsGrid.setAttribute("aria-label", "Sprint KPI Metrics");
  shell.appendChild(metricsGrid);

  // Sprint capacity panel & load progress bar
  const capacityPanel = createEl("section", "capacity-panel");
  capacityPanel.setAttribute("aria-label", "Sprint Capacity Load");

  const capacityHeader = createEl("div", "capacity-header");

  const capacityInputs = createEl("div", "capacity-inputs");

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

  const bufferControl = createEl("div", "capacity-control");
  const bufferLabel = createEl("label", "field-label", "Buffer %");
  bufferLabel.htmlFor = "buffer-pct-input";
  const bufferInput = createEl("input", "number-input");
  bufferInput.id = "buffer-pct-input";
  bufferInput.type = "number";
  bufferInput.min = "0";
  bufferInput.max = "50";
  bufferInput.step = "1";
  bufferInput.value = String(state.bufferPct);
  bufferInput.addEventListener("input", () => handleBufferChange(bufferInput.value));
  bufferInput.addEventListener("change", () => handleBufferChange(bufferInput.value));
  bufferControl.appendChild(bufferLabel);
  bufferControl.appendChild(bufferInput);

  capacityInputs.appendChild(capacityControl);
  capacityInputs.appendChild(bufferControl);

  const capacitySummary = createEl("div", "capacity-summary");
  const capacitySummaryText = createEl("span");
  const capacityBadge = createEl("span", "badge badge-done", "On Track");
  capacitySummary.appendChild(capacitySummaryText);
  capacitySummary.appendChild(capacityBadge);

  capacityHeader.appendChild(capacityInputs);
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

  const searchControls = createEl("div", "search-controls");

  const assigneeGroup = createEl("div", "field-group");
  const assigneeLabel = createEl("label", "field-label", "Assignee");
  assigneeLabel.htmlFor = "assignee-select";
  const assigneeSelect = createEl("select", "select-input");
  assigneeSelect.id = "assignee-select";
  for (const optionValue of ASSIGNEE_OPTIONS) {
    const opt = createEl("option", undefined, optionValue);
    opt.value = optionValue;
    assigneeSelect.appendChild(opt);
  }
  assigneeSelect.value = state.selectedAssignee;
  assigneeSelect.addEventListener("change", () =>
    handleAssigneeChange(assigneeSelect.value)
  );
  assigneeGroup.appendChild(assigneeLabel);
  assigneeGroup.appendChild(assigneeSelect);

  const searchGroup = createEl("div", "field-group");
  const searchLabel = createEl("label", "field-label", "Search tasks");
  searchLabel.htmlFor = "search-tasks-input";
  const searchInput = createEl("input", "text-input");
  searchInput.id = "search-tasks-input";
  searchInput.type = "text";
  searchInput.placeholder = "Title or assignee...";
  searchInput.value = state.searchQuery;
  searchInput.addEventListener("input", () => handleSearchChange(searchInput.value));
  searchGroup.appendChild(searchLabel);
  searchGroup.appendChild(searchInput);

  const openOnlyGroup = createEl("div", "checkbox-control");
  const openOnlyCheckbox = createEl("input", "checkbox-input");
  openOnlyCheckbox.id = "open-only-checkbox";
  openOnlyCheckbox.type = "checkbox";
  openOnlyCheckbox.checked = state.openOnly;
  openOnlyCheckbox.addEventListener("change", () =>
    handleOpenOnlyChange(openOnlyCheckbox.checked)
  );
  const openOnlyLabel = createEl("label", "field-label", "Open only");
  openOnlyLabel.htmlFor = "open-only-checkbox";
  openOnlyGroup.appendChild(openOnlyCheckbox);
  openOnlyGroup.appendChild(openOnlyLabel);

  searchControls.appendChild(assigneeGroup);
  searchControls.appendChild(searchGroup);
  searchControls.appendChild(openOnlyGroup);
  controlsBar.appendChild(searchControls);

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
    darkModeCheckbox,
    capacityInput,
    bufferInput,
    capacitySummaryText,
    capacityBadge,
    progressBar,
    progressFill,
    trackButtons,
    assigneeSelect,
    searchInput,
    openOnlyCheckbox,
    chartContainer,
    tasksContainer,
  };

  render();
}

function render(): void {
  if (!domRefs) {
    return;
  }

  // Theme
  document.documentElement.classList.toggle("dark", state.darkMode);
  document.body.classList.toggle("dark", state.darkMode);
  domRefs.darkModeCheckbox.checked = state.darkMode;

  const visibleTasks = getVisibleTasks(state);
  const totalPoints = sumPoints(visibleTasks);
  const completedPoints = sumCompletedPoints(visibleTasks);
  const remainingPoints = sumRemainingPoints(visibleTasks);
  const effectiveCapacity = computeEffectiveCapacity(state.capacityPts, state.bufferPct);
  const isOverCapacity = totalPoints > effectiveCapacity;

  // Metrics
  domRefs.metricsGrid.replaceChildren(
    createMetricCard("Total Points", String(totalPoints)),
    createMetricCard("Completed Points", String(completedPoints)),
    createMetricCard("Remaining Points", String(remainingPoints)),
    createMetricCard("Effective Capacity", String(effectiveCapacity))
  );

  // Capacity bar & badge
  if (document.activeElement !== domRefs.capacityInput) {
    domRefs.capacityInput.value = String(state.capacityPts);
  }
  if (document.activeElement !== domRefs.bufferInput) {
    domRefs.bufferInput.value = String(state.bufferPct);
  }
  domRefs.capacitySummaryText.textContent = `${totalPoints} / ${effectiveCapacity} effective pts`;
  domRefs.capacityBadge.textContent = isOverCapacity ? "Over Capacity" : "On Track";
  domRefs.capacityBadge.className = isOverCapacity ? "badge badge-over" : "badge badge-done";

  domRefs.progressBar.setAttribute("aria-valuenow", String(totalPoints));
  domRefs.progressBar.setAttribute("aria-valuemax", String(effectiveCapacity));
  const fillPct =
    effectiveCapacity > 0
      ? Math.min(100, Math.round((totalPoints / effectiveCapacity) * 100))
      : totalPoints > 0
        ? 100
        : 0;
  domRefs.progressFill.style.width = `${fillPct}%`;
  domRefs.progressFill.className = isOverCapacity
    ? "progress-fill progress-fill-over"
    : "progress-fill";

  // Track filter buttons & search/open-only controls
  for (const [track, btn] of domRefs.trackButtons.entries()) {
    const isActive = state.selectedTrack === track;
    btn.className = isActive ? "btn btn-active" : "btn";
    btn.setAttribute("aria-pressed", String(isActive));
  }
  if (document.activeElement !== domRefs.searchInput) {
    domRefs.searchInput.value = state.searchQuery;
  }
  domRefs.assigneeSelect.value = state.selectedAssignee;
  domRefs.openOnlyCheckbox.checked = state.openOnly;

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
