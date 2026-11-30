(() => {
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

  const SVG_NS = "http://www.w3.org/2000/svg";

  const state: AppState = {
    incidents: INITIAL_INCIDENTS.map((inc) => ({ ...inc })),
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

  function getVisibleIncidents(): Incident[] {
    if (state.statusFilter === "All") {
      return state.incidents;
    }
    return state.incidents.filter((inc) => inc.status === state.statusFilter);
  }

  function advanceIncident(id: number): void {
    const target = state.incidents.find((inc) => inc.id === id);
    if (!target) {
      return;
    }
    target.status = getNextStatus(target.status);
    render();
  }

  function setStatusFilter(filter: StatusFilter): void {
    state.statusFilter = filter;
    render();
  }

  function createMetricCard(label: string, value: string): HTMLDivElement {
    const card = document.createElement("div");
    card.className = "metric-card";
    card.setAttribute("data-metric-label", label);

    const labelSpan = document.createElement("span");
    labelSpan.textContent = label;

    const valueStrong = document.createElement("strong");
    valueStrong.className = "metric-value";
    valueStrong.textContent = value;

    card.append(labelSpan, valueStrong);
    return card;
  }

  function createImpactChart(visibleIncidents: readonly Incident[]): SVGSVGElement {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Impact by Incident");
    svg.setAttribute("class", "chart-svg");

    const width = 760;
    const height = 240;
    const padLeft = 40;
    const padRight = 24;
    const padTop = 28;
    const padBottom = 44;
    const plotWidth = width - padLeft - padRight;
    const plotHeight = height - padTop - padBottom;

    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("width", String(width));
    svg.setAttribute("height", String(height));

    const axisLine = document.createElementNS(SVG_NS, "line");
    axisLine.setAttribute("x1", String(padLeft));
    axisLine.setAttribute("y1", String(padTop + plotHeight));
    axisLine.setAttribute("x2", String(width - padRight));
    axisLine.setAttribute("y2", String(padTop + plotHeight));
    axisLine.setAttribute("class", "chart-axis");
    svg.appendChild(axisLine);

    if (visibleIncidents.length === 0) {
      const emptyText = document.createElementNS(SVG_NS, "text");
      emptyText.setAttribute("x", String(width / 2));
      emptyText.setAttribute("y", String(height / 2));
      emptyText.setAttribute("text-anchor", "middle");
      emptyText.setAttribute("class", "chart-value");
      emptyText.textContent = "No incidents match the current filter.";
      svg.appendChild(emptyText);
      return svg;
    }

    const maxUsers = Math.max(
      1,
      ...visibleIncidents.map((inc) => inc.affectedUsers)
    );
    const slotWidth = plotWidth / visibleIncidents.length;
    const barWidth = Math.min(84, Math.max(24, slotWidth * 0.56));

    visibleIncidents.forEach((inc, index) => {
      const ratio = inc.affectedUsers / maxUsers;
      const barHeight = Math.max(4, Math.round(ratio * plotHeight));
      const x = padLeft + index * slotWidth + (slotWidth - barWidth) / 2;
      const y = padTop + plotHeight - barHeight;

      const rect = document.createElementNS(SVG_NS, "rect");
      rect.setAttribute("x", x.toFixed(1));
      rect.setAttribute("y", y.toFixed(1));
      rect.setAttribute("width", barWidth.toFixed(1));
      rect.setAttribute("height", String(barHeight));
      rect.setAttribute("rx", "4");
      rect.setAttribute("class", "chart-bar");
      rect.setAttribute("data-bar-label", inc.name);
      rect.setAttribute("data-bar-value", String(inc.affectedUsers));
      svg.appendChild(rect);

      const valueText = document.createElementNS(SVG_NS, "text");
      valueText.setAttribute("x", (x + barWidth / 2).toFixed(1));
      valueText.setAttribute("y", (y - 6).toFixed(1));
      valueText.setAttribute("text-anchor", "middle");
      valueText.setAttribute("class", "chart-value");
      valueText.textContent = String(inc.affectedUsers);
      svg.appendChild(valueText);

      const labelText = document.createElementNS(SVG_NS, "text");
      labelText.setAttribute("x", (x + barWidth / 2).toFixed(1));
      labelText.setAttribute("y", String(padTop + plotHeight + 20));
      labelText.setAttribute("text-anchor", "middle");
      labelText.setAttribute("class", "chart-label");
      labelText.textContent = inc.name;
      svg.appendChild(labelText);
    });

    return svg;
  }

  function createIncidentCard(incident: Incident): HTMLElement {
    const card = document.createElement("article");
    card.className = "incident-card";

    const header = document.createElement("div");
    header.className = "incident-header";

    const title = document.createElement("h3");
    title.className = "incident-title";
    title.textContent = incident.name;

    const badges = document.createElement("div");
    badges.className = "badge-group";

    const severityBadge = document.createElement("span");
    severityBadge.className = `badge badge-severity-${incident.severity.toLowerCase()}`;
    severityBadge.textContent = incident.severity;

    const statusBadge = document.createElement("span");
    statusBadge.className = `badge badge-status-${incident.status.toLowerCase()}`;
    statusBadge.textContent = incident.status;

    badges.append(severityBadge, statusBadge);
    header.append(title, badges);

    const stats = document.createElement("dl");
    stats.className = "incident-stats";

    const usersStat = document.createElement("div");
    usersStat.className = "incident-stat";
    const usersDt = document.createElement("dt");
    usersDt.textContent = "Affected Users";
    const usersDd = document.createElement("dd");
    usersDd.textContent = String(incident.affectedUsers);
    usersStat.append(usersDt, usersDd);

    const latencyStat = document.createElement("div");
    latencyStat.className = "incident-stat";
    const latencyDt = document.createElement("dt");
    latencyDt.textContent = "Latency";
    const latencyDd = document.createElement("dd");
    latencyDd.textContent = `${incident.latencyMs} ms`;
    latencyStat.append(latencyDt, latencyDd);

    stats.append(usersStat, latencyStat);

    const actions = document.createElement("div");
    actions.className = "incident-actions";

    const advanceBtn = document.createElement("button");
    advanceBtn.type = "button";
    advanceBtn.className = "btn btn-primary";
    advanceBtn.textContent = `Advance ${incident.name}`;
    advanceBtn.addEventListener("click", () => advanceIncident(incident.id));

    actions.appendChild(advanceBtn);
    card.append(header, stats, actions);
    return card;
  }

  function render(): void {
    const root = document.getElementById("app");
    if (!root) {
      return;
    }

    const visibleIncidents = getVisibleIncidents();
    const impactedUsers = visibleIncidents.reduce(
      (sum, inc) => sum + inc.affectedUsers,
      0
    );

    const container = document.createElement("main");
    container.className = "board-container";

    const header = document.createElement("header");
    header.className = "board-header";
    const heading = document.createElement("h1");
    heading.textContent = "Incident Operations Board";
    header.appendChild(heading);

    const filterNav = document.createElement("nav");
    filterNav.className = "filter-bar";
    filterNav.setAttribute("aria-label", "Incident Status Filter");
    STATUS_FILTERS.forEach((filter) => {
      const btn = document.createElement("button");
      btn.type = "button";
      const isActive = state.statusFilter === filter;
      btn.className = isActive ? "btn btn-active" : "btn";
      btn.setAttribute("aria-pressed", String(isActive));
      btn.textContent = filter;
      btn.addEventListener("click", () => setStatusFilter(filter));
      filterNav.appendChild(btn);
    });

    const metricsSection = document.createElement("section");
    metricsSection.className = "metrics-grid";
    metricsSection.setAttribute("aria-label", "Key Metrics");
    metricsSection.append(
      createMetricCard("Visible Incidents", String(visibleIncidents.length)),
      createMetricCard("Impacted Users", String(impactedUsers))
    );

    const chartSection = document.createElement("section");
    chartSection.className = "chart-section";
    const chartHeading = document.createElement("h2");
    chartHeading.textContent = "Impact by Incident";
    chartSection.append(chartHeading, createImpactChart(visibleIncidents));

    const incidentsSection = document.createElement("section");
    incidentsSection.className = "incidents-section";
    const incidentsHeading = document.createElement("h2");
    incidentsHeading.textContent = "Incidents";
    incidentsSection.appendChild(incidentsHeading);

    if (visibleIncidents.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No incidents match the selected status filter.";
      incidentsSection.appendChild(empty);
    } else {
      const grid = document.createElement("div");
      grid.className = "incidents-grid";
      visibleIncidents.forEach((inc) => {
        grid.appendChild(createIncidentCard(inc));
      });
      incidentsSection.appendChild(grid);
    }

    container.append(
      header,
      filterNav,
      metricsSection,
      chartSection,
      incidentsSection
    );

    root.replaceChildren(container);
  }

  document.addEventListener("DOMContentLoaded", render);
  if (document.readyState !== "loading") {
    render();
  }
})();
