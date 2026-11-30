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
  activeTrack: TrackFilter;
  activeAssignee: string;
  capacity: number;
  bufferPercent: number;
  searchQuery: string;
  openOnly: boolean;
  darkMode: boolean;
  nextId: number;
}

interface DomRefs {
  filterButtons: Map<TrackFilter, HTMLButtonElement>;
  assigneeSelect: HTMLSelectElement;
  capacityInput: HTMLInputElement;
  bufferInput: HTMLInputElement;
  searchInput: HTMLInputElement;
  openOnlyCheckbox: HTMLInputElement;
  darkModeCheckbox: HTMLInputElement;
  metricsGrid: HTMLElement;
  loadStatusBadge: HTMLSpanElement;
  loadSummary: HTMLSpanElement;
  progressTrack: HTMLDivElement;
  progressFill: HTMLDivElement;
  chartWrapper: HTMLElement;
  tasksHeading: HTMLHeadingElement;
  tasksBody: HTMLElement;
}

const TRACK_FILTERS: readonly TrackFilter[] = ["All", "Backend", "Frontend", "Infra"];
const ASSIGNEE_OPTIONS: readonly string[] = ["All", "Ada", "Linus", "Grace"];
const SVG_NS = "http://www.w3.org/2000/svg";

function createInitialTasks(): SprintTask[] {
  return [
    { id: 1, title: "OAuth PKCE Flow", track: "Backend", points: 8, assignee: "Ada", done: false },
    { id: 2, title: "BIR Web Lowerer", track: "Frontend", points: 8, assignee: "Linus", done: true },
    { id: 3, title: "WCAG Audit Pass", track: "Frontend", points: 5, assignee: "Grace", done: false },
    { id: 4, title: "SQLite Index Tune", track: "Infra", points: 5, assignee: "Linus", done: false },
    { id: 5, title: "Docs & Examples", track: "Infra", points: 3, assignee: "Ada", done: true },
  ];
}

const state: AppState = {
  tasks: createInitialTasks(),
  activeTrack: "All",
  activeAssignee: "All",
  capacity: 30,
  bufferPercent: 20,
  searchQuery: "",
  openOnly: false,
  darkMode: false,
  nextId: 6,
};

let domRefs: DomRefs | null = null;

function getVisibleTasks(): SprintTask[] {
  const query = state.searchQuery.trim().toLowerCase();
  return state.tasks.filter((task) => {
    if (state.activeTrack !== "All" && task.track !== state.activeTrack) {
      return false;
    }
    if (state.activeAssignee !== "All" && task.assignee !== state.activeAssignee) {
      return false;
    }
    if (state.openOnly && task.done) {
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

function getTotalPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + task.points, 0);
}

function getCompletedPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + (task.done ? task.points : 0), 0);
}

function getRemainingPoints(tasks: readonly SprintTask[]): number {
  return tasks.reduce((sum, task) => sum + (task.done ? 0 : task.points), 0);
}

function getEffectiveCapacity(): number {
  return Math.trunc((state.capacity * (100 - state.bufferPercent)) / 100);
}

function adjustPoints(taskId: number, delta: number): void {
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
  state.activeTrack = track;
  render();
}

function completeVisibleTasks(): void {
  for (const task of getVisibleTasks()) {
    task.done = true;
  }
  render();
}

function resetSprint(): void {
  state.tasks = createInitialTasks();
  state.activeTrack = "All";
  state.activeAssignee = "All";
  state.searchQuery = "";
  state.openOnly = false;
  state.capacity = 30;
  state.bufferPercent = 20;
  state.nextId = 6;

  if (domRefs) {
    domRefs.assigneeSelect.value = state.activeAssignee;
    domRefs.searchInput.value = state.searchQuery;
    domRefs.openOnlyCheckbox.checked = state.openOnly;
    domRefs.capacityInput.value = String(state.capacity);
    domRefs.bufferInput.value = String(state.bufferPercent);
  }
  render();
}

function createMetricCard(label: string, value: string): HTMLElement {
  const card = document.createElement("div");
  card.className = "metric-card";
  card.dataset.metricLabel = label;

  const labelEl = document.createElement("span");
  labelEl.textContent = label;

  const valueEl = document.createElement("strong");
  valueEl.className = "metric-value";
  valueEl.textContent = value;

  card.append(labelEl, valueEl);
  return card;
}

function createSvgElement<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs: Record<string, string>
): SVGElementTagNameMap[K] {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, val] of Object.entries(attrs)) {
    el.setAttribute(key, val);
  }
  return el;
}

function renderBarChart(tasks: readonly SprintTask[]): SVGSVGElement {
  const chartWidth = 760;
  const chartHeight = 240;
  const padLeft = 40;
  const padRight = 24;
  const padTop = 28;
  const padBottom = 56;
  const plotWidth = chartWidth - padLeft - padRight;
  const plotHeight = chartHeight - padTop - padBottom;

  const svg = createSvgElement("svg", {
    role: "img",
    "aria-label": "Points by Task",
    class: "chart-svg",
    viewBox: `0 0 ${chartWidth} ${chartHeight}`,
    width: String(chartWidth),
    height: String(chartHeight),
  });

  const baselineY = padTop + plotHeight;
  svg.appendChild(
    createSvgElement("line", {
      x1: String(padLeft),
      y1: String(baselineY),
      x2: String(chartWidth - padRight),
      y2: String(baselineY),
      stroke: "var(--bar-grid)",
      "stroke-width": "1.5",
    })
  );

  if (tasks.length === 0) {
    const emptyText = createSvgElement("text", {
      x: String(chartWidth / 2),
      y: String(chartHeight / 2),
      "text-anchor": "middle",
      class: "chart-label",
    });
    emptyText.textContent = "No tasks match the active filter.";
    svg.appendChild(emptyText);
    return svg;
  }

  const maxPoints = Math.max(1, ...tasks.map((task) => task.points));
  const slotWidth = plotWidth / tasks.length;
  const barWidth = Math.min(72, Math.max(24, slotWidth * 0.56));

  tasks.forEach((task, index) => {
    const barHeight = Math.max(6, (task.points / maxPoints) * plotHeight);
    const centerX = padLeft + index * slotWidth + slotWidth / 2;
    const x = centerX - barWidth / 2;
    const y = baselineY - barHeight;

    const rect = createSvgElement("rect", {
      x: x.toFixed(1),
      y: y.toFixed(1),
      width: barWidth.toFixed(1),
      height: barHeight.toFixed(1),
      rx: "4",
      fill: task.done ? "var(--bar-done)" : "var(--bar-open)",
      "data-bar-label": task.title,
      "data-bar-value": String(task.points),
    });
    svg.appendChild(rect);

    const valueLabel = createSvgElement("text", {
      x: centerX.toFixed(1),
      y: (y - 8).toFixed(1),
      "text-anchor": "middle",
      class: "chart-value-label",
    });
    valueLabel.textContent = String(task.points);
    svg.appendChild(valueLabel);

    const nameLabel = createSvgElement("text", {
      x: centerX.toFixed(1),
      y: String(baselineY + 20),
      "text-anchor": "middle",
      class: "chart-label",
    });
    nameLabel.textContent = task.title.length > 16 ? `${task.title.slice(0, 15)}…` : task.title;
    svg.appendChild(nameLabel);
  });

  return svg;
}

function createTaskCard(task: SprintTask): HTMLElement {
  const card = document.createElement("article");
  card.className = "task-card";

  const header = document.createElement("div");
  header.className = "task-card-header";

  const title = document.createElement("h3");
  title.className = "task-title";
  title.textContent = task.title;

  const badgeRow = document.createElement("div");
  badgeRow.className = "badge-row";

  const trackBadge = document.createElement("span");
  trackBadge.className = `badge badge-track-${task.track.toLowerCase()}`;
  trackBadge.textContent = task.track;

  const statusBadge = document.createElement("span");
  statusBadge.className = `badge ${task.done ? "badge-done" : "badge-open"}`;
  statusBadge.textContent = task.done ? "Done" : "Open";

  badgeRow.append(trackBadge, statusBadge);
  header.append(title, badgeRow);

  const meta = document.createElement("div");
  meta.className = "task-meta";

  const assigneeEl = document.createElement("span");
  assigneeEl.append("Assignee: ");
  const assigneeVal = document.createElement("strong");
  assigneeVal.textContent = task.assignee;
  assigneeEl.appendChild(assigneeVal);

  const pointsEl = document.createElement("span");
  pointsEl.append("Points: ");
  const pointsVal = document.createElement("strong");
  pointsVal.textContent = String(task.points);
  pointsEl.appendChild(pointsVal);

  meta.append(assigneeEl, pointsEl);

  const actions = document.createElement("div");
  actions.className = "task-actions";

  const incBtn = document.createElement("button");
  incBtn.type = "button";
  incBtn.textContent = `+1 ${task.title}`;
  incBtn.addEventListener("click", () => adjustPoints(task.id, 1));

  const decBtn = document.createElement("button");
  decBtn.type = "button";
  decBtn.textContent = `-1 ${task.title}`;
  decBtn.addEventListener("click", () => adjustPoints(task.id, -1));

  const toggleBtn = document.createElement("button");
  toggleBtn.type = "button";
  toggleBtn.className = task.done ? "" : "btn-primary";
  toggleBtn.textContent = `Toggle ${task.title}`;
  toggleBtn.addEventListener("click", () => toggleTaskDone(task.id));

  actions.append(incBtn, decBtn, toggleBtn);
  card.append(header, meta, actions);
  return card;
}

function mountApp(): DomRefs | null {
  const root = document.getElementById("app");
  if (!root) {
    return null;
  }

  const shell = document.createElement("main");
  shell.className = "planner-shell";

  const header = document.createElement("header");
  header.className = "planner-header";

  const headingGroup = document.createElement("div");
  const h1 = document.createElement("h1");
  h1.textContent = "Sprint Capacity Planner";
  const subtitle = document.createElement("p");
  subtitle.className = "planner-subtitle";
  subtitle.textContent = "Track sprint story points, capacity limits, and engineering tracks.";
  headingGroup.append(h1, subtitle);

  const headerActions = document.createElement("div");
  headerActions.className = "header-actions";

  const completeVisibleBtn = document.createElement("button");
  completeVisibleBtn.type = "button";
  completeVisibleBtn.className = "btn-primary";
  completeVisibleBtn.textContent = "Complete Visible";
  completeVisibleBtn.addEventListener("click", () => completeVisibleTasks());

  const resetBtn = document.createElement("button");
  resetBtn.type = "button";
  resetBtn.textContent = "Reset Sprint";
  resetBtn.addEventListener("click", () => resetSprint());

  const darkModeField = document.createElement("div");
  darkModeField.className = "checkbox-group";

  const darkModeCheckbox = document.createElement("input");
  darkModeCheckbox.id = "dark-mode-checkbox";
  darkModeCheckbox.type = "checkbox";
  darkModeCheckbox.checked = state.darkMode;
  darkModeCheckbox.addEventListener("change", () => {
    state.darkMode = darkModeCheckbox.checked;
    render();
  });

  const darkModeLabel = document.createElement("label");
  darkModeLabel.htmlFor = "dark-mode-checkbox";
  darkModeLabel.textContent = "Dark mode";

  darkModeField.append(darkModeCheckbox, darkModeLabel);
  headerActions.append(completeVisibleBtn, resetBtn, darkModeField);
  header.append(headingGroup, headerActions);

  const controlsBar = document.createElement("section");
  controlsBar.className = "controls-bar";
  controlsBar.setAttribute("aria-label", "Sprint filters and capacity");

  const filterGroup = document.createElement("div");
  filterGroup.className = "filter-group";

  const filterLabel = document.createElement("span");
  filterLabel.className = "filter-label";
  filterLabel.textContent = "Track:";
  filterGroup.appendChild(filterLabel);

  const filterButtons = new Map<TrackFilter, HTMLButtonElement>();
  for (const track of TRACK_FILTERS) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "filter-btn";
    btn.textContent = track;
    btn.addEventListener("click", () => setTrackFilter(track));
    filterButtons.set(track, btn);
    filterGroup.appendChild(btn);
  }

  const capacityField = document.createElement("div");
  capacityField.className = "field-group";

  const capacityLabel = document.createElement("label");
  capacityLabel.htmlFor = "capacity-pts-input";
  capacityLabel.textContent = "Capacity pts";

  const capacityInput = document.createElement("input");
  capacityInput.id = "capacity-pts-input";
  capacityInput.type = "number";
  capacityInput.min = "0";
  capacityInput.step = "1";
  capacityInput.value = String(state.capacity);
  capacityInput.addEventListener("input", () => {
    const parsed = Number.parseInt(capacityInput.value, 10);
    if (Number.isFinite(parsed) && parsed >= 0) {
      state.capacity = parsed;
      render();
    }
  });
  capacityInput.addEventListener("blur", () => {
    const parsed = Number.parseInt(capacityInput.value, 10);
    if (!Number.isFinite(parsed) || parsed < 0) {
      capacityInput.value = String(state.capacity);
    }
  });

  capacityField.append(capacityLabel, capacityInput);

  const bufferField = document.createElement("div");
  bufferField.className = "field-group";

  const bufferLabel = document.createElement("label");
  bufferLabel.htmlFor = "buffer-pct-input";
  bufferLabel.textContent = "Buffer %";

  const bufferInput = document.createElement("input");
  bufferInput.id = "buffer-pct-input";
  bufferInput.type = "number";
  bufferInput.min = "0";
  bufferInput.max = "50";
  bufferInput.step = "1";
  bufferInput.value = String(state.bufferPercent);
  bufferInput.addEventListener("input", () => {
    const parsed = Number.parseInt(bufferInput.value, 10);
    if (Number.isFinite(parsed)) {
      state.bufferPercent = Math.min(50, Math.max(0, parsed));
      render();
    }
  });
  bufferInput.addEventListener("blur", () => {
    bufferInput.value = String(state.bufferPercent);
  });

  bufferField.append(bufferLabel, bufferInput);

  const searchField = document.createElement("div");
  searchField.className = "field-group";

  const searchLabel = document.createElement("label");
  searchLabel.htmlFor = "search-tasks-input";
  searchLabel.textContent = "Search tasks";

  const searchInput = document.createElement("input");
  searchInput.id = "search-tasks-input";
  searchInput.type = "text";
  searchInput.placeholder = "Title or assignee...";
  searchInput.value = state.searchQuery;
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value;
    render();
  });
  searchField.append(searchLabel, searchInput);

  const openOnlyField = document.createElement("div");
  openOnlyField.className = "checkbox-group";

  const openOnlyCheckbox = document.createElement("input");
  openOnlyCheckbox.id = "open-only-checkbox";
  openOnlyCheckbox.type = "checkbox";
  openOnlyCheckbox.checked = state.openOnly;
  openOnlyCheckbox.addEventListener("change", () => {
    state.openOnly = openOnlyCheckbox.checked;
    render();
  });

  const openOnlyLabel = document.createElement("label");
  openOnlyLabel.htmlFor = "open-only-checkbox";
  openOnlyLabel.textContent = "Open only";

  openOnlyField.append(openOnlyCheckbox, openOnlyLabel);

  const assigneeField = document.createElement("div");
  assigneeField.className = "field-group";

  const assigneeLabel = document.createElement("label");
  assigneeLabel.htmlFor = "assignee-filter-select";
  assigneeLabel.textContent = "Assignee";

  const assigneeSelect = document.createElement("select");
  assigneeSelect.id = "assignee-filter-select";
  for (const name of ASSIGNEE_OPTIONS) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    assigneeSelect.appendChild(option);
  }
  assigneeSelect.value = state.activeAssignee;
  assigneeSelect.addEventListener("change", () => {
    state.activeAssignee = assigneeSelect.value;
    render();
  });

  assigneeField.append(assigneeLabel, assigneeSelect);

  controlsBar.append(
    filterGroup,
    assigneeField,
    capacityField,
    bufferField,
    searchField,
    openOnlyField
  );

  const metricsGrid = document.createElement("section");
  metricsGrid.className = "metrics-grid";
  metricsGrid.setAttribute("aria-label", "Sprint metrics");

  const loadSection = document.createElement("section");
  loadSection.className = "load-section";

  const loadHeader = document.createElement("div");
  loadHeader.className = "load-header";

  const loadTitleRow = document.createElement("div");
  loadTitleRow.className = "load-title-row";
  const loadHeading = document.createElement("h2");
  loadHeading.textContent = "Sprint Load";
  const loadStatusBadge = document.createElement("span");
  loadStatusBadge.className = "badge";
  loadTitleRow.append(loadHeading, loadStatusBadge);

  const loadSummary = document.createElement("span");
  loadSummary.className = "load-summary";
  loadHeader.append(loadTitleRow, loadSummary);

  const progressTrack = document.createElement("div");
  progressTrack.className = "progress-track";
  progressTrack.setAttribute("role", "progressbar");
  progressTrack.setAttribute("aria-label", "Sprint Load");
  progressTrack.setAttribute("aria-valuemin", "0");

  const progressFill = document.createElement("div");
  progressFill.className = "progress-fill";
  progressTrack.appendChild(progressFill);

  loadSection.append(loadHeader, progressTrack);

  const chartSection = document.createElement("section");
  chartSection.className = "chart-section";
  const chartHeading = document.createElement("h2");
  chartHeading.textContent = "Points by Task";
  const chartWrapper = document.createElement("div");
  chartWrapper.className = "chart-wrapper";
  chartSection.append(chartHeading, chartWrapper);

  const tasksSection = document.createElement("section");
  tasksSection.className = "tasks-section";
  const tasksHeading = document.createElement("h2");
  const tasksBody = document.createElement("div");
  tasksSection.append(tasksHeading, tasksBody);

  shell.append(header, controlsBar, metricsGrid, loadSection, chartSection, tasksSection);
  root.replaceChildren(shell);

  return {
    filterButtons,
    assigneeSelect,
    capacityInput,
    bufferInput,
    searchInput,
    openOnlyCheckbox,
    darkModeCheckbox,
    metricsGrid,
    loadStatusBadge,
    loadSummary,
    progressTrack,
    progressFill,
    chartWrapper,
    tasksHeading,
    tasksBody,
  };
}

function render(): void {
  if (!domRefs) {
    domRefs = mountApp();
  }
  if (!domRefs) {
    return;
  }

  const theme = state.darkMode ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  document.body.dataset.theme = theme;
  domRefs.darkModeCheckbox.checked = state.darkMode;

  const visibleTasks = getVisibleTasks();
  const totalPoints = getTotalPoints(visibleTasks);
  const completedPoints = getCompletedPoints(visibleTasks);
  const remainingPoints = getRemainingPoints(visibleTasks);
  const effectiveCapacity = getEffectiveCapacity();
  const isOverCapacity = totalPoints > effectiveCapacity;

  for (const [track, btn] of domRefs.filterButtons.entries()) {
    const isActive = state.activeTrack === track;
    btn.classList.toggle("is-active", isActive);
    btn.setAttribute("aria-pressed", String(isActive));
  }

  domRefs.metricsGrid.replaceChildren(
    createMetricCard("Total Points", String(totalPoints)),
    createMetricCard("Completed Points", String(completedPoints)),
    createMetricCard("Remaining Points", String(remainingPoints)),
    createMetricCard("Effective Capacity", String(effectiveCapacity))
  );

  domRefs.loadStatusBadge.textContent = isOverCapacity ? "Over Capacity" : "On Track";
  domRefs.loadStatusBadge.className = `badge ${isOverCapacity ? "badge-danger" : "badge-done"}`;
  domRefs.loadSummary.textContent = `${totalPoints} / ${effectiveCapacity} effective pts (${state.capacity} raw, ${state.bufferPercent}% buffer)`;

  domRefs.progressTrack.setAttribute("aria-valuenow", String(totalPoints));
  domRefs.progressTrack.setAttribute("aria-valuemax", String(effectiveCapacity));
  const fillPercent =
    effectiveCapacity > 0
      ? Math.min(100, Math.round((totalPoints / effectiveCapacity) * 100))
      : totalPoints > 0
        ? 100
        : 0;
  domRefs.progressFill.style.width = `${fillPercent}%`;
  domRefs.progressFill.classList.toggle("is-over", isOverCapacity);

  domRefs.chartWrapper.replaceChildren(renderBarChart(visibleTasks));

  domRefs.tasksHeading.textContent = `Sprint Tasks (${visibleTasks.length})`;
  if (visibleTasks.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No sprint tasks found for this filter.";
    domRefs.tasksBody.replaceChildren(empty);
  } else {
    const taskList = document.createElement("div");
    taskList.className = "task-list";
    for (const task of visibleTasks) {
      taskList.appendChild(createTaskCard(task));
    }
    domRefs.tasksBody.replaceChildren(taskList);
  }
}

render();
