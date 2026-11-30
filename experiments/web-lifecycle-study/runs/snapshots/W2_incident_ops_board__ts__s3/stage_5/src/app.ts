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

const STATUS_FILTERS: readonly StatusFilter[] = [
  "All",
  "Open",
  "Investigating",
  "Resolved",
];

const SEVERITY_FILTERS: readonly SeverityFilter[] = [
  "All",
  "Critical",
  "High",
  "Medium",
];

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

const state: AppState = {
  incidents: INITIAL_INCIDENTS.map((item) => ({ ...item })),
  statusFilter: "All",
  severityFilter: "All",
  searchQuery: "",
  slaLimitMs: 250,
  hideResolved: false,
  nightShift: false,
};

function applyTheme(nightShift: boolean): void {
  const theme = nightShift ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", theme);
  document.body.setAttribute("data-theme", theme);
}

function isSlaBreached(incident: Incident, slaLimitMs: number): boolean {
  return incident.latencyMs > slaLimitMs;
}

function getNextStatus(status: IncidentStatus): IncidentStatus {
  switch (status) {
    case "Open":
      return "Investigating";
    case "Investigating":
      return "Resolved";
    case "Resolved":
      return "Open";
  }
}

function getEscalatedSeverity(severity: Severity): Severity {
  switch (severity) {
    case "Low":
      return "Medium";
    case "Medium":
      return "High";
    case "High":
      return "Critical";
    case "Critical":
      return "Critical";
  }
}

function getVisibleIncidents(currentState: AppState): Incident[] {
  const query = currentState.searchQuery.trim().toLowerCase();
  return currentState.incidents.filter((incident) => {
    if (currentState.hideResolved && incident.status === "Resolved") {
      return false;
    }
    if (
      currentState.statusFilter !== "All" &&
      incident.status !== currentState.statusFilter
    ) {
      return false;
    }
    if (
      currentState.severityFilter !== "All" &&
      incident.severity !== currentState.severityFilter
    ) {
      return false;
    }
    if (query.length > 0 && !incident.name.toLowerCase().includes(query)) {
      return false;
    }
    return true;
  });
}

function createElement<K extends keyof HTMLElementTagNameMap>(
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

function createSvgElement<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs: Record<string, string>
): SVGElementTagNameMap[K] {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) {
    el.setAttribute(key, value);
  }
  return el;
}

function createMetricCard(label: string, value: string): HTMLDivElement {
  const card = createElement("div", "metric-card");
  card.setAttribute("data-metric-label", label);

  const labelSpan = createElement("span", "metric-label", label);
  const valueStrong = createElement("strong", "metric-value", value);

  card.append(labelSpan, valueStrong);
  return card;
}

function buildImpactChart(visible: Incident[]): SVGSVGElement {
  const width = 760;
  const height = 240;
  const padLeft = 40;
  const padRight = 24;
  const padTop = 28;
  const padBottom = 56;
  const plotWidth = width - padLeft - padRight;
  const plotHeight = height - padTop - padBottom;

  const svg = createSvgElement("svg", {
    role: "img",
    "aria-label": "Impact by Incident",
    class: "impact-chart",
    viewBox: `0 0 ${width} ${height}`,
    width: String(width),
    height: String(height),
  });

  const baselineY = padTop + plotHeight;
  svg.appendChild(
    createSvgElement("line", {
      class: "chart-axis",
      x1: String(padLeft),
      y1: String(baselineY),
      x2: String(width - padRight),
      y2: String(baselineY),
    })
  );

  if (visible.length === 0) {
    const emptyText = createSvgElement("text", {
      class: "chart-label",
      x: String(width / 2),
      y: String(height / 2),
      "text-anchor": "middle",
    });
    emptyText.textContent = "No incidents match the current filter";
    svg.appendChild(emptyText);
    return svg;
  }

  const maxUsers = Math.max(1, ...visible.map((inc) => inc.affectedUsers));
  const slotWidth = plotWidth / visible.length;
  const barWidth = Math.min(72, Math.max(24, slotWidth * 0.56));

  visible.forEach((incident, index) => {
    const rawHeight = (incident.affectedUsers / maxUsers) * plotHeight;
    const barHeight = Math.max(4, Math.round(rawHeight));
    const centerX = padLeft + slotWidth * index + slotWidth / 2;
    const x = Math.round(centerX - barWidth / 2);
    const y = Math.round(baselineY - barHeight);

    const rect = createSvgElement("rect", {
      class: "chart-bar",
      x: String(x),
      y: String(y),
      width: String(Math.round(barWidth)),
      height: String(barHeight),
      rx: "4",
      "data-bar-label": incident.name,
      "data-bar-value": String(incident.affectedUsers),
    });

    const valueLabel = createSvgElement("text", {
      class: "chart-value",
      x: String(Math.round(centerX)),
      y: String(Math.max(16, y - 8)),
      "text-anchor": "middle",
    });
    valueLabel.textContent = String(incident.affectedUsers);

    const nameLabel = createSvgElement("text", {
      class: "chart-label",
      x: String(Math.round(centerX)),
      y: String(baselineY + 22),
      "text-anchor": "middle",
    });
    const shortName =
      incident.name.length > 16
        ? `${incident.name.slice(0, 15)}…`
        : incident.name;
    nameLabel.textContent = shortName;

    svg.append(rect, valueLabel, nameLabel);
  });

  return svg;
}

function buildIncidentCard(incident: Incident): HTMLElement {
  const card = createElement("article", "incident-card");
  card.setAttribute("data-incident-id", String(incident.id));

  const header = createElement("div", "incident-card-header");
  const title = createElement("h3", "incident-name", incident.name);

  const badgeRow = createElement("div", "badge-row");
  const severityBadge = createElement(
    "span",
    `badge badge-severity-${incident.severity.toLowerCase()}`,
    incident.severity
  );
  const statusBadge = createElement(
    "span",
    `badge badge-status-${incident.status.toLowerCase()}`,
    incident.status
  );
  const breached = isSlaBreached(incident, state.slaLimitMs);
  const slaBadge = createElement(
    "span",
    breached ? "badge badge-sla-breach" : "badge badge-sla-ok",
    breached ? "SLA Breach" : "Within SLA"
  );
  badgeRow.append(severityBadge, statusBadge, slaBadge);
  header.append(title, badgeRow);

  const stats = createElement("dl", "incident-stats");

  const usersStat = createElement("div", "incident-stat");
  usersStat.append(
    createElement("dt", undefined, "Affected Users"),
    createElement("dd", undefined, String(incident.affectedUsers))
  );

  const latencyStat = createElement("div", "incident-stat");
  latencyStat.append(
    createElement("dt", undefined, "Latency"),
    createElement("dd", undefined, `${incident.latencyMs} ms`)
  );

  stats.append(usersStat, latencyStat);

  const actions = createElement("div", "incident-actions");
  const advanceBtn = createElement(
    "button",
    "btn-primary",
    `Advance ${incident.name}`
  );
  advanceBtn.type = "button";
  advanceBtn.addEventListener("click", () => {
    incident.status = getNextStatus(incident.status);
    renderDynamicRegions();
  });
  actions.appendChild(advanceBtn);

  if (incident.severity !== "Critical") {
    const escalateBtn = createElement(
      "button",
      "btn-escalate",
      `Escalate ${incident.name}`
    );
    escalateBtn.type = "button";
    escalateBtn.addEventListener("click", () => {
      incident.severity = getEscalatedSeverity(incident.severity);
      incident.affectedUsers += 100;
      renderDynamicRegions();
    });
    actions.appendChild(escalateBtn);
  }

  card.append(header, stats, actions);
  return card;
}

let filterButtonsMap = new Map<StatusFilter, HTMLButtonElement>();
let severitySelectEl: HTMLSelectElement | null = null;
let searchInputEl: HTMLInputElement | null = null;
let slaInputEl: HTMLInputElement | null = null;
let hideResolvedCheckboxEl: HTMLInputElement | null = null;
let metricsContainer: HTMLElement | null = null;
let progressContainer: HTMLElement | null = null;
let chartContainer: HTMLElement | null = null;
let incidentListContainer: HTMLElement | null = null;

function syncControlsFromState(): void {
  if (severitySelectEl) {
    severitySelectEl.value = state.severityFilter;
  }
  if (searchInputEl) {
    searchInputEl.value = state.searchQuery;
  }
  if (slaInputEl) {
    slaInputEl.value = String(state.slaLimitMs);
  }
  if (hideResolvedCheckboxEl) {
    hideResolvedCheckboxEl.checked = state.hideResolved;
  }
}

function resetBoard(): void {
  state.incidents = INITIAL_INCIDENTS.map((item) => ({ ...item }));
  state.statusFilter = "All";
  state.severityFilter = "All";
  state.searchQuery = "";
  state.slaLimitMs = 250;
  state.hideResolved = false;
  syncControlsFromState();
  renderDynamicRegions();
}

function buildResolutionProgress(incidents: readonly Incident[]): HTMLElement {
  const totalCount = incidents.length;
  const resolvedCount = incidents.filter(
    (incident) => incident.status === "Resolved"
  ).length;
  const pct = totalCount > 0 ? Math.round((resolvedCount / totalCount) * 100) : 0;

  const wrapper = createElement("div");

  const header = createElement("div", "progress-header");
  header.append(
    createElement("span", "progress-title", "Resolution Rate"),
    createElement(
      "span",
      "progress-summary",
      `${resolvedCount} of ${totalCount} resolved (${pct}%)`
    )
  );

  const track = createElement("div", "progress-track");
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-label", "Resolution Rate");
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", String(totalCount));
  track.setAttribute("aria-valuenow", String(resolvedCount));

  const fill = createElement("div", "progress-fill");
  fill.style.width = `${pct}%`;
  track.appendChild(fill);

  wrapper.append(header, track);
  return wrapper;
}

function renderDynamicRegions(): void {
  for (const [filter, btn] of filterButtonsMap.entries()) {
    const isActive = state.statusFilter === filter;
    btn.classList.toggle("is-active", isActive);
    btn.setAttribute("aria-pressed", String(isActive));
  }

  const visible = getVisibleIncidents(state);
  const impactedUsers = visible.reduce(
    (sum, incident) => sum + incident.affectedUsers,
    0
  );
  const slaBreaches = visible.filter((incident) =>
    isSlaBreached(incident, state.slaLimitMs)
  ).length;
  const criticalOpen = visible.filter(
    (incident) =>
      incident.severity === "Critical" && incident.status !== "Resolved"
  ).length;

  if (metricsContainer) {
    metricsContainer.replaceChildren(
      createMetricCard("Visible Incidents", String(visible.length)),
      createMetricCard("Impacted Users", String(impactedUsers)),
      createMetricCard("SLA Breaches", String(slaBreaches)),
      createMetricCard("Critical Open", String(criticalOpen))
    );
  }

  if (progressContainer) {
    progressContainer.replaceChildren(buildResolutionProgress(state.incidents));
  }

  if (chartContainer) {
    chartContainer.replaceChildren(buildImpactChart(visible));
  }

  if (incidentListContainer) {
    if (visible.length === 0) {
      incidentListContainer.replaceChildren(
        createElement("div", "empty-state", "No incidents match the selected filter.")
      );
    } else {
      incidentListContainer.replaceChildren(
        ...visible.map((incident) => buildIncidentCard(incident))
      );
    }
  }
}

function mountApp(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const shell = createElement("main", "board-shell");

  const header = createElement("header", "board-header");
  const titleGroup = createElement("div");
  titleGroup.append(
    createElement("h1", undefined, "Incident Operations Board"),
    createElement(
      "p",
      "board-subtitle",
      "Real-time incident triage, impact monitoring, and workflow transitions"
    )
  );
  header.appendChild(titleGroup);

  const headerActions = createElement("div", "header-actions");

  const nightShiftField = createElement("div", "checkbox-group");
  const nightShiftCheckbox = createElement("input");
  nightShiftCheckbox.id = "night-shift";
  nightShiftCheckbox.type = "checkbox";
  nightShiftCheckbox.setAttribute("aria-label", "Night shift");
  nightShiftCheckbox.checked = state.nightShift;
  nightShiftCheckbox.addEventListener("change", () => {
    state.nightShift = nightShiftCheckbox.checked;
    applyTheme(state.nightShift);
  });
  const nightShiftLabel = createElement("label", "field-label", "Night shift");
  nightShiftLabel.htmlFor = "night-shift";
  nightShiftField.append(nightShiftCheckbox, nightShiftLabel);

  const resolveAllBtn = createElement(
    "button",
    "btn-resolve-all",
    "Resolve All Visible"
  );
  resolveAllBtn.type = "button";
  resolveAllBtn.addEventListener("click", () => {
    const visible = getVisibleIncidents(state);
    for (const incident of visible) {
      incident.status = "Resolved";
    }
    renderDynamicRegions();
  });

  const resetBtn = createElement("button", "btn-reset", "Reset Board");
  resetBtn.type = "button";
  resetBtn.addEventListener("click", () => {
    resetBoard();
  });

  headerActions.append(nightShiftField, resolveAllBtn, resetBtn);
  header.appendChild(headerActions);

  const controlsBar = createElement("section", "controls-bar");
  controlsBar.setAttribute("aria-label", "Incident Filters");

  const filterGroup = createElement("div", "filter-group");
  filterGroup.setAttribute("role", "group");
  filterGroup.setAttribute("aria-label", "Status Filter");
  filterGroup.appendChild(createElement("span", "filter-label", "Status:"));

  filterButtonsMap = new Map<StatusFilter, HTMLButtonElement>();
  for (const filter of STATUS_FILTERS) {
    const btn = createElement("button", undefined, filter);
    btn.type = "button";
    btn.addEventListener("click", () => {
      state.statusFilter = filter;
      renderDynamicRegions();
    });
    filterButtonsMap.set(filter, btn);
    filterGroup.appendChild(btn);
  }
  controlsBar.appendChild(filterGroup);

  const queryControls = createElement("div", "query-controls");

  const severityField = createElement("div", "field-group");
  const severityLabel = createElement("label", "field-label", "Severity");
  severityLabel.htmlFor = "severity-filter";
  const severitySelect = createElement("select");
  severitySelect.id = "severity-filter";
  severitySelect.setAttribute("aria-label", "Severity");
  for (const severityOption of SEVERITY_FILTERS) {
    const opt = createElement("option", undefined, severityOption);
    opt.value = severityOption;
    severitySelect.appendChild(opt);
  }
  severitySelect.value = state.severityFilter;
  severitySelectEl = severitySelect;
  severitySelect.addEventListener("change", () => {
    state.severityFilter = severitySelect.value as SeverityFilter;
    renderDynamicRegions();
  });
  severityField.append(severityLabel, severitySelect);

  const searchField = createElement("div", "field-group");
  const searchLabel = createElement("label", "field-label", "Search incidents");
  searchLabel.htmlFor = "search-incidents";
  const searchInput = createElement("input");
  searchInput.id = "search-incidents";
  searchInput.type = "text";
  searchInput.setAttribute("aria-label", "Search incidents");
  searchInput.placeholder = "Filter by name...";
  searchInput.value = state.searchQuery;
  searchInputEl = searchInput;
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value;
    renderDynamicRegions();
  });
  searchField.append(searchLabel, searchInput);

  const slaField = createElement("div", "field-group");
  const slaLabel = createElement("label", "field-label", "SLA Limit ms");
  slaLabel.htmlFor = "sla-limit-ms";
  const slaInput = createElement("input", "sla-input");
  slaInput.id = "sla-limit-ms";
  slaInput.type = "number";
  slaInput.min = "0";
  slaInput.setAttribute("aria-label", "SLA Limit ms");
  slaInput.value = String(state.slaLimitMs);
  slaInputEl = slaInput;
  const handleSlaChange = (): void => {
    const raw = slaInput.value.trim();
    const parsed = raw === "" ? 0 : Number(raw);
    if (Number.isFinite(parsed)) {
      state.slaLimitMs = parsed;
      renderDynamicRegions();
    }
  };
  slaInput.addEventListener("input", handleSlaChange);
  slaInput.addEventListener("change", handleSlaChange);
  slaField.append(slaLabel, slaInput);

  const hideResolvedField = createElement("div", "checkbox-group");
  const hideResolvedCheckbox = createElement("input");
  hideResolvedCheckbox.id = "hide-resolved";
  hideResolvedCheckbox.type = "checkbox";
  hideResolvedCheckbox.setAttribute("aria-label", "Hide resolved");
  hideResolvedCheckbox.checked = state.hideResolved;
  hideResolvedCheckboxEl = hideResolvedCheckbox;
  hideResolvedCheckbox.addEventListener("change", () => {
    state.hideResolved = hideResolvedCheckbox.checked;
    renderDynamicRegions();
  });
  const hideResolvedLabel = createElement("label", "field-label", "Hide resolved");
  hideResolvedLabel.htmlFor = "hide-resolved";
  hideResolvedField.append(hideResolvedCheckbox, hideResolvedLabel);

  queryControls.append(severityField, searchField, slaField, hideResolvedField);
  controlsBar.appendChild(queryControls);

  const metricsSection = createElement("section", "metrics-grid");
  metricsSection.setAttribute("aria-label", "Key Performance Indicators");
  metricsContainer = metricsSection;

  const progressSection = createElement("section", "progress-section");
  progressSection.setAttribute("aria-label", "Resolution Progress");
  progressContainer = progressSection;

  const chartSection = createElement("section", "chart-section");
  chartSection.appendChild(
    createElement("h2", "section-heading", "Impact by Incident")
  );
  const chartBox = createElement("div", "chart-container");
  chartContainer = chartBox;
  chartSection.appendChild(chartBox);

  const incidentsSection = createElement("section", "incidents-section");
  incidentsSection.appendChild(
    createElement("h2", "section-heading", "Active Incidents")
  );
  const listEl = createElement("div", "incident-list");
  incidentListContainer = listEl;
  incidentsSection.appendChild(listEl);

  shell.append(
    header,
    controlsBar,
    metricsSection,
    progressSection,
    chartSection,
    incidentsSection
  );

  root.replaceChildren(shell);
  applyTheme(state.nightShift);
  renderDynamicRegions();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mountApp);
} else {
  mountApp();
}
