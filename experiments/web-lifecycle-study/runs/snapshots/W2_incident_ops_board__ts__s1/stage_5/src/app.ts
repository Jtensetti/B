type Severity = "Critical" | "High" | "Medium" | "Low";
type SeverityFilter = "All" | "Critical" | "High" | "Medium";
type IncidentStatus = "Open" | "Investigating" | "Resolved";
type StatusFilter = "All" | IncidentStatus;

interface Incident {
  id: number;
  name: string;
  severity: Severity;
  status: IncidentStatus;
  affectedUsers: number;
  latencyMs: number;
}

interface AppState {
  incidents: Incident[];
  statusFilter: StatusFilter;
  severityFilter: SeverityFilter;
  searchQuery: string;
  slaLimitMs: number;
  hideResolved: boolean;
  nightShift: boolean;
}

const SEVERITY_FILTERS: readonly SeverityFilter[] = [
  "All",
  "Critical",
  "High",
  "Medium",
];

const STATUS_FILTERS: readonly StatusFilter[] = [
  "All",
  "Open",
  "Investigating",
  "Resolved",
];

const NEXT_STATUS: Record<IncidentStatus, IncidentStatus> = {
  Open: "Investigating",
  Investigating: "Resolved",
  Resolved: "Open",
};

const ESCALATED_SEVERITY: Record<Exclude<Severity, "Critical">, Severity> = {
  Low: "Medium",
  Medium: "High",
  High: "Critical",
};

const INITIAL_INCIDENTS: readonly Incident[] = [
  {
    id: 1,
    name: "Auth 502 Spike",
    severity: "Critical",
    status: "Open",
    affectedUsers: 1200,
    latencyMs: 420,
  },
  {
    id: 2,
    name: "EU DB Lag",
    severity: "High",
    status: "Investigating",
    affectedUsers: 600,
    latencyMs: 310,
  },
  {
    id: 3,
    name: "Webhook Retry Storm",
    severity: "High",
    status: "Open",
    affectedUsers: 450,
    latencyMs: 280,
  },
  {
    id: 4,
    name: "CDN Cache Stale",
    severity: "Medium",
    status: "Resolved",
    affectedUsers: 150,
    latencyMs: 120,
  },
  {
    id: 5,
    name: "Billing Sync Delay",
    severity: "Medium",
    status: "Investigating",
    affectedUsers: 300,
    latencyMs: 210,
  },
];

const SVG_NS = "http://www.w3.org/2000/svg";

const state: AppState = {
  incidents: INITIAL_INCIDENTS.map((item) => ({ ...item })),
  statusFilter: "All",
  severityFilter: "All",
  searchQuery: "",
  slaLimitMs: 250,
  hideResolved: false,
  nightShift: false,
};

function isSlaBreach(incident: Incident, slaLimitMs: number): boolean {
  return incident.latencyMs > slaLimitMs;
}

function getVisibleIncidents(current: AppState): Incident[] {
  const query = current.searchQuery.trim().toLowerCase();
  return current.incidents.filter((item) => {
    if (current.hideResolved && item.status === "Resolved") {
      return false;
    }
    if (current.statusFilter !== "All" && item.status !== current.statusFilter) {
      return false;
    }
    if (
      current.severityFilter !== "All" &&
      item.severity !== current.severityFilter
    ) {
      return false;
    }
    if (query.length > 0 && !item.name.toLowerCase().includes(query)) {
      return false;
    }
    return true;
  });
}

function advanceIncidentStatus(incidentId: number): void {
  const target = state.incidents.find((item) => item.id === incidentId);
  if (!target) {
    return;
  }
  target.status = NEXT_STATUS[target.status];
  renderDynamicSections();
}

function escalateIncident(incidentId: number): void {
  const target = state.incidents.find((item) => item.id === incidentId);
  if (!target || target.severity === "Critical") {
    return;
  }
  target.severity = ESCALATED_SEVERITY[target.severity];
  target.affectedUsers += 100;
  renderDynamicSections();
}

function setStatusFilter(filter: StatusFilter): void {
  state.statusFilter = filter;
  renderDynamicSections();
}

function applyTheme(): void {
  if (state.nightShift) {
    document.documentElement.setAttribute("data-theme", "dark");
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
}

function resolveAllVisible(): void {
  const visible = getVisibleIncidents(state);
  for (const incident of visible) {
    incident.status = "Resolved";
  }
  renderDynamicSections();
}

function resetBoard(): void {
  state.incidents = INITIAL_INCIDENTS.map((item) => ({ ...item }));
  state.statusFilter = "All";
  state.severityFilter = "All";
  state.searchQuery = "";
  state.slaLimitMs = 250;
  state.hideResolved = false;

  if (severitySelectEl) {
    severitySelectEl.value = state.severityFilter;
  }
  if (searchInputEl) {
    searchInputEl.value = state.searchQuery;
  }
  if (slaInputEl) {
    slaInputEl.value = String(state.slaLimitMs);
  }
  if (hideResolvedInputEl) {
    hideResolvedInputEl.checked = state.hideResolved;
  }

  renderDynamicSections();
}

function createMetricCard(label: string, value: string): HTMLDivElement {
  const card = document.createElement("div");
  card.className = "metric-card";
  card.setAttribute("data-metric-label", label);

  const labelEl = document.createElement("span");
  labelEl.className = "metric-label";
  labelEl.textContent = label;

  const valueEl = document.createElement("strong");
  valueEl.className = "metric-value";
  valueEl.textContent = value;

  card.append(labelEl, valueEl);
  return card;
}

function createImpactChart(visible: readonly Incident[]): SVGSVGElement {
  const width = 760;
  const height = 260;
  const padTop = 28;
  const padBottom = 48;
  const padX = 32;
  const plotWidth = width - padX * 2;
  const plotHeight = height - padTop - padBottom;

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Impact by Incident");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "impact-chart");

  const axisLine = document.createElementNS(SVG_NS, "line");
  axisLine.setAttribute("x1", String(padX));
  axisLine.setAttribute("y1", String(padTop + plotHeight));
  axisLine.setAttribute("x2", String(width - padX));
  axisLine.setAttribute("y2", String(padTop + plotHeight));
  axisLine.setAttribute("class", "chart-axis");
  svg.appendChild(axisLine);

  if (visible.length === 0) {
    const emptyText = document.createElementNS(SVG_NS, "text");
    emptyText.setAttribute("x", String(width / 2));
    emptyText.setAttribute("y", String(height / 2));
    emptyText.setAttribute("text-anchor", "middle");
    emptyText.setAttribute("class", "chart-label");
    emptyText.textContent = "No incidents match the current filter.";
    svg.appendChild(emptyText);
    return svg;
  }

  const maxUsers = Math.max(1, ...visible.map((item) => item.affectedUsers));
  const slotWidth = plotWidth / visible.length;
  const barWidth = Math.min(84, Math.max(28, slotWidth * 0.56));

  visible.forEach((incident, index) => {
    const barHeight = Math.max(
      4,
      Math.round((incident.affectedUsers / maxUsers) * plotHeight)
    );
    const x = Math.round(padX + index * slotWidth + (slotWidth - barWidth) / 2);
    const y = padTop + plotHeight - barHeight;

    const rect = document.createElementNS(SVG_NS, "rect");
    rect.setAttribute("x", String(x));
    rect.setAttribute("y", String(y));
    rect.setAttribute("width", String(Math.round(barWidth)));
    rect.setAttribute("height", String(barHeight));
    rect.setAttribute("rx", "4");
    rect.setAttribute("class", "chart-bar");
    rect.setAttribute("data-bar-label", incident.name);
    rect.setAttribute("data-bar-value", String(incident.affectedUsers));
    svg.appendChild(rect);

    const valText = document.createElementNS(SVG_NS, "text");
    valText.setAttribute("x", String(Math.round(x + barWidth / 2)));
    valText.setAttribute("y", String(y - 8));
    valText.setAttribute("text-anchor", "middle");
    valText.setAttribute("class", "chart-value");
    valText.textContent = String(incident.affectedUsers);
    svg.appendChild(valText);

    const nameText = document.createElementNS(SVG_NS, "text");
    nameText.setAttribute("x", String(Math.round(x + barWidth / 2)));
    nameText.setAttribute("y", String(padTop + plotHeight + 22));
    nameText.setAttribute("text-anchor", "middle");
    nameText.setAttribute("class", "chart-label");
    const shortName =
      incident.name.length > 16
        ? `${incident.name.slice(0, 15)}…`
        : incident.name;
    nameText.textContent = shortName;
    svg.appendChild(nameText);
  });

  return svg;
}

function createIncidentCard(incident: Incident): HTMLElement {
  const card = document.createElement("article");
  card.className = "incident-card";
  card.setAttribute("data-incident-id", String(incident.id));

  const header = document.createElement("div");
  header.className = "incident-header";

  const title = document.createElement("h3");
  title.className = "incident-title";
  title.textContent = incident.name;

  const badges = document.createElement("div");
  badges.className = "badges-row";

  const sevBadge = document.createElement("span");
  sevBadge.className = `badge badge-sev-${incident.severity.toLowerCase()}`;
  sevBadge.textContent = incident.severity;

  const statusBadge = document.createElement("span");
  statusBadge.className = `badge badge-status-${incident.status.toLowerCase()}`;
  statusBadge.textContent = incident.status;

  const breach = isSlaBreach(incident, state.slaLimitMs);
  const slaBadge = document.createElement("span");
  slaBadge.className = breach ? "badge badge-sla-breach" : "badge badge-sla-ok";
  slaBadge.textContent = breach ? "SLA Breach" : "Within SLA";

  badges.append(sevBadge, statusBadge, slaBadge);
  header.append(title, badges);

  const stats = document.createElement("div");
  stats.className = "incident-stats";

  const usersStat = document.createElement("div");
  usersStat.className = "stat-item";
  const usersLabel = document.createElement("span");
  usersLabel.className = "stat-label";
  usersLabel.textContent = "Affected Users";
  const usersVal = document.createElement("span");
  usersVal.className = "stat-val";
  usersVal.textContent = String(incident.affectedUsers);
  usersStat.append(usersLabel, usersVal);

  const latencyStat = document.createElement("div");
  latencyStat.className = "stat-item";
  const latencyLabel = document.createElement("span");
  latencyLabel.className = "stat-label";
  latencyLabel.textContent = "Latency";
  const latencyVal = document.createElement("span");
  latencyVal.className = "stat-val";
  latencyVal.textContent = `${incident.latencyMs} ms`;
  latencyStat.append(latencyLabel, latencyVal);

  stats.append(usersStat, latencyStat);

  const actions = document.createElement("div");
  actions.className = "incident-actions";

  const advanceBtn = document.createElement("button");
  advanceBtn.type = "button";
  advanceBtn.textContent = `Advance ${incident.name}`;
  advanceBtn.addEventListener("click", () => advanceIncidentStatus(incident.id));
  actions.appendChild(advanceBtn);

  if (incident.severity !== "Critical") {
    const escalateBtn = document.createElement("button");
    escalateBtn.type = "button";
    escalateBtn.className = "btn-escalate";
    escalateBtn.textContent = `Escalate ${incident.name}`;
    escalateBtn.addEventListener("click", () => escalateIncident(incident.id));
    actions.appendChild(escalateBtn);
  }

  card.append(header, stats, actions);
  return card;
}

let filterButtonsContainer: HTMLElement | null = null;
let metricsContainer: HTMLElement | null = null;
let progressContainer: HTMLElement | null = null;
let chartContainer: HTMLElement | null = null;
let incidentsContainer: HTMLElement | null = null;
let severitySelectEl: HTMLSelectElement | null = null;
let searchInputEl: HTMLInputElement | null = null;
let slaInputEl: HTMLInputElement | null = null;
let hideResolvedInputEl: HTMLInputElement | null = null;

function renderDynamicSections(): void {
  const visible = getVisibleIncidents(state);
  const impactedUsers = visible.reduce((sum, item) => sum + item.affectedUsers, 0);
  const slaBreaches = visible.filter((item) =>
    isSlaBreach(item, state.slaLimitMs)
  ).length;
  const criticalOpen = visible.filter(
    (item) => item.severity === "Critical" && item.status !== "Resolved"
  ).length;
  const totalIncidents = state.incidents.length;
  const resolvedTotal = state.incidents.filter(
    (item) => item.status === "Resolved"
  ).length;
  const resolutionPercent =
    totalIncidents > 0 ? Math.round((resolvedTotal / totalIncidents) * 100) : 0;

  if (filterButtonsContainer) {
    filterButtonsContainer.replaceChildren();
    const label = document.createElement("span");
    label.className = "filter-group-label";
    label.textContent = "Status:";
    filterButtonsContainer.appendChild(label);

    for (const filter of STATUS_FILTERS) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = filter;
      const isActive = state.statusFilter === filter;
      btn.setAttribute("aria-pressed", String(isActive));
      if (isActive) {
        btn.className = "btn-active";
      }
      btn.addEventListener("click", () => setStatusFilter(filter));
      filterButtonsContainer.appendChild(btn);
    }
  }

  if (metricsContainer) {
    metricsContainer.replaceChildren(
      createMetricCard("Visible Incidents", String(visible.length)),
      createMetricCard("Impacted Users", String(impactedUsers)),
      createMetricCard("SLA Breaches", String(slaBreaches)),
      createMetricCard("Critical Open", String(criticalOpen))
    );
  }

  if (progressContainer) {
    const headerRow = document.createElement("div");
    headerRow.className = "progress-header";

    const titleEl = document.createElement("span");
    titleEl.className = "progress-title";
    titleEl.textContent = "Resolution Rate";

    const summaryEl = document.createElement("span");
    summaryEl.className = "progress-summary";
    summaryEl.textContent = `${resolvedTotal} / ${totalIncidents} resolved (${resolutionPercent}%)`;

    headerRow.append(titleEl, summaryEl);

    const progressBar = document.createElement("div");
    progressBar.className = "progress-track";
    progressBar.setAttribute("role", "progressbar");
    progressBar.setAttribute("aria-label", "Resolution Rate");
    progressBar.setAttribute("aria-valuemin", "0");
    progressBar.setAttribute("aria-valuemax", String(totalIncidents));
    progressBar.setAttribute("aria-valuenow", String(resolvedTotal));

    const fill = document.createElement("div");
    fill.className = "progress-fill";
    fill.style.width = `${resolutionPercent}%`;
    progressBar.appendChild(fill);

    progressContainer.replaceChildren(headerRow, progressBar);
  }

  if (chartContainer) {
    chartContainer.replaceChildren(createImpactChart(visible));
  }

  if (incidentsContainer) {
    incidentsContainer.replaceChildren();
    if (visible.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No incidents match the selected filters.";
      incidentsContainer.appendChild(empty);
    } else {
      const grid = document.createElement("div");
      grid.className = "incidents-grid";
      for (const incident of visible) {
        grid.appendChild(createIncidentCard(incident));
      }
      incidentsContainer.appendChild(grid);
    }
  }
}

function mountApp(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const shell = document.createElement("main");
  shell.className = "board-shell";

  const header = document.createElement("header");
  header.className = "board-header";

  const titleGroup = document.createElement("div");
  const h1 = document.createElement("h1");
  h1.textContent = "Incident Operations Board";
  const subtitle = document.createElement("p");
  subtitle.className = "board-subtitle";
  subtitle.textContent = "Real-time triage, user impact visibility, and status lifecycle tracking.";
  titleGroup.append(h1, subtitle);

  const headerActions = document.createElement("div");
  headerActions.className = "header-actions";

  const nightShiftLabel = document.createElement("label");
  nightShiftLabel.className = "checkbox-field";
  nightShiftLabel.htmlFor = "night-shift";
  const nightShiftInput = document.createElement("input");
  nightShiftInput.id = "night-shift";
  nightShiftInput.type = "checkbox";
  nightShiftInput.checked = state.nightShift;
  nightShiftInput.addEventListener("change", () => {
    state.nightShift = nightShiftInput.checked;
    applyTheme();
  });
  const nightShiftText = document.createElement("span");
  nightShiftText.textContent = "Night shift";
  nightShiftLabel.append(nightShiftInput, nightShiftText);

  const resolveAllBtn = document.createElement("button");
  resolveAllBtn.type = "button";
  resolveAllBtn.className = "btn-resolve";
  resolveAllBtn.textContent = "Resolve All Visible";
  resolveAllBtn.addEventListener("click", resolveAllVisible);

  const resetBtn = document.createElement("button");
  resetBtn.type = "button";
  resetBtn.textContent = "Reset Board";
  resetBtn.addEventListener("click", resetBoard);

  headerActions.append(nightShiftLabel, resolveAllBtn, resetBtn);
  header.append(titleGroup, headerActions);

  const controls = document.createElement("section");
  controls.className = "controls-panel";
  controls.setAttribute("aria-label", "Incident Filters");

  filterButtonsContainer = document.createElement("div");
  filterButtonsContainer.className = "filter-group";

  const secondaryControls = document.createElement("div");
  secondaryControls.className = "controls-secondary";

  const severityGroup = document.createElement("div");
  severityGroup.className = "field-group";
  const severityLabel = document.createElement("label");
  severityLabel.htmlFor = "severity-filter";
  severityLabel.textContent = "Severity";
  const severitySelect = document.createElement("select");
  severitySelect.id = "severity-filter";
  for (const level of SEVERITY_FILTERS) {
    const option = document.createElement("option");
    option.value = level;
    option.textContent = level;
    severitySelect.appendChild(option);
  }
  severitySelect.value = state.severityFilter;
  severitySelect.addEventListener("change", () => {
    state.severityFilter = severitySelect.value as SeverityFilter;
    renderDynamicSections();
  });
  severitySelectEl = severitySelect;
  severityGroup.append(severityLabel, severitySelect);

  const searchGroup = document.createElement("div");
  searchGroup.className = "field-group";
  const searchLabel = document.createElement("label");
  searchLabel.htmlFor = "search-incidents";
  searchLabel.textContent = "Search incidents";
  const searchInput = document.createElement("input");
  searchInput.id = "search-incidents";
  searchInput.type = "text";
  searchInput.placeholder = "Filter by incident name...";
  searchInput.value = state.searchQuery;
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value;
    renderDynamicSections();
  });
  searchInputEl = searchInput;
  searchGroup.append(searchLabel, searchInput);

  const slaGroup = document.createElement("div");
  slaGroup.className = "field-group";
  const slaLabel = document.createElement("label");
  slaLabel.htmlFor = "sla-limit-ms";
  slaLabel.textContent = "SLA Limit ms";
  const slaInput = document.createElement("input");
  slaInput.id = "sla-limit-ms";
  slaInput.type = "number";
  slaInput.min = "0";
  slaInput.step = "10";
  slaInput.value = String(state.slaLimitMs);
  const handleSlaChange = (): void => {
    const raw = slaInput.value.trim();
    if (raw === "") {
      return;
    }
    const parsed = Number(raw);
    if (Number.isFinite(parsed) && parsed >= 0) {
      state.slaLimitMs = parsed;
      renderDynamicSections();
    }
  };
  slaInput.addEventListener("input", handleSlaChange);
  slaInput.addEventListener("change", handleSlaChange);
  slaInputEl = slaInput;
  slaGroup.append(slaLabel, slaInput);

  const hideResolvedLabel = document.createElement("label");
  hideResolvedLabel.className = "checkbox-field";
  hideResolvedLabel.htmlFor = "hide-resolved";
  const hideResolvedInput = document.createElement("input");
  hideResolvedInput.id = "hide-resolved";
  hideResolvedInput.type = "checkbox";
  hideResolvedInput.checked = state.hideResolved;
  hideResolvedInput.addEventListener("change", () => {
    state.hideResolved = hideResolvedInput.checked;
    renderDynamicSections();
  });
  hideResolvedInputEl = hideResolvedInput;
  const hideResolvedText = document.createElement("span");
  hideResolvedText.textContent = "Hide resolved";
  hideResolvedLabel.append(hideResolvedInput, hideResolvedText);

  secondaryControls.append(severityGroup, searchGroup, slaGroup, hideResolvedLabel);
  controls.append(filterButtonsContainer, secondaryControls);

  metricsContainer = document.createElement("section");
  metricsContainer.className = "metrics-grid";
  metricsContainer.setAttribute("aria-label", "Key Metrics");

  progressContainer = document.createElement("section");
  progressContainer.className = "progress-panel";
  progressContainer.setAttribute("aria-label", "Resolution Progress");

  const chartPanel = document.createElement("section");
  chartPanel.className = "chart-panel";
  const chartHeading = document.createElement("h2");
  chartHeading.className = "panel-heading";
  chartHeading.textContent = "Impact by Incident";
  chartContainer = document.createElement("div");
  chartContainer.className = "chart-wrapper";
  chartPanel.append(chartHeading, chartContainer);

  const incidentsSection = document.createElement("section");
  incidentsSection.className = "incidents-section";
  const listHeading = document.createElement("h2");
  listHeading.className = "panel-heading";
  listHeading.textContent = "Active Incidents";
  incidentsContainer = document.createElement("div");
  incidentsSection.append(listHeading, incidentsContainer);

  shell.append(
    header,
    controls,
    metricsContainer,
    progressContainer,
    chartPanel,
    incidentsSection
  );
  root.replaceChildren(shell);

  renderDynamicSections();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mountApp, { once: true });
} else {
  mountApp();
}
