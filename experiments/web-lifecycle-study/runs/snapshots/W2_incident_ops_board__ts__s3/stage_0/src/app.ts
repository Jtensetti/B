type Severity = "Critical" | "High" | "Medium" | "Low";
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
}

const STATUS_FILTERS: readonly StatusFilter[] = [
  "All",
  "Open",
  "Investigating",
  "Resolved",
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
};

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

function getVisibleIncidents(currentState: AppState): Incident[] {
  if (currentState.statusFilter === "All") {
    return currentState.incidents;
  }
  return currentState.incidents.filter(
    (incident) => incident.status === currentState.statusFilter
  );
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
  badgeRow.append(severityBadge, statusBadge);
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

  card.append(header, stats, actions);
  return card;
}

let filterButtonsMap = new Map<StatusFilter, HTMLButtonElement>();
let metricsContainer: HTMLElement | null = null;
let chartContainer: HTMLElement | null = null;
let incidentListContainer: HTMLElement | null = null;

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

  if (metricsContainer) {
    metricsContainer.replaceChildren(
      createMetricCard("Visible Incidents", String(visible.length)),
      createMetricCard("Impacted Users", String(impactedUsers))
    );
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

  const metricsSection = createElement("section", "metrics-grid");
  metricsSection.setAttribute("aria-label", "Key Performance Indicators");
  metricsContainer = metricsSection;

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
    chartSection,
    incidentsSection
  );

  root.replaceChildren(shell);
  renderDynamicRegions();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mountApp);
} else {
  mountApp();
}
