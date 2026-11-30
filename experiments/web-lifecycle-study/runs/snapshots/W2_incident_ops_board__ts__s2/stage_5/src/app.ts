(() => {
  type Severity = "Critical" | "High" | "Medium";
  type SeverityFilter = "All" | Severity;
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

  interface DomRefs {
    filterButtons: Map<StatusFilter, HTMLButtonElement>;
    severitySelect: HTMLSelectElement;
    searchInput: HTMLInputElement;
    slaInput: HTMLInputElement;
    hideResolvedCheckbox: HTMLInputElement;
    nightShiftCheckbox: HTMLInputElement;
    metricsSection: HTMLElement;
    progressBar: HTMLDivElement;
    progressFill: HTMLDivElement;
    progressSummary: HTMLSpanElement;
    chartContainer: HTMLDivElement;
    incidentsContainer: HTMLDivElement;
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

  const SVG_NS = "http://www.w3.org/2000/svg";

  const state: AppState = {
    incidents: INITIAL_INCIDENTS.map((inc) => ({ ...inc })),
    statusFilter: "All",
    severityFilter: "All",
    searchQuery: "",
    slaLimitMs: 250,
    hideResolved: false,
    nightShift: false,
  };

  let refs: DomRefs | null = null;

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
    const query = state.searchQuery.trim().toLowerCase();
    return state.incidents.filter((inc) => {
      if (state.hideResolved && inc.status === "Resolved") {
        return false;
      }
      if (state.statusFilter !== "All" && inc.status !== state.statusFilter) {
        return false;
      }
      if (
        state.severityFilter !== "All" &&
        inc.severity !== state.severityFilter
      ) {
        return false;
      }
      if (query.length > 0 && !inc.name.toLowerCase().includes(query)) {
        return false;
      }
      return true;
    });
  }

  function advanceIncident(id: number): void {
    const target = state.incidents.find((inc) => inc.id === id);
    if (!target) {
      return;
    }
    target.status = getNextStatus(target.status);
    renderDynamicViews();
  }

  function escalateIncident(id: number): void {
    const target = state.incidents.find((inc) => inc.id === id);
    if (!target || target.severity === "Critical") {
      return;
    }
    if (target.severity === "Medium") {
      target.severity = "High";
    } else if (target.severity === "High") {
      target.severity = "Critical";
    }
    target.affectedUsers += 100;
    renderDynamicViews();
  }

  function setStatusFilter(filter: StatusFilter): void {
    state.statusFilter = filter;
    renderDynamicViews();
  }

  function setSeverityFilter(filter: SeverityFilter): void {
    state.severityFilter = filter;
    renderDynamicViews();
  }

  function setSearchQuery(query: string): void {
    state.searchQuery = query;
    renderDynamicViews();
  }

  function setSlaLimitMs(rawValue: string): void {
    const trimmed = rawValue.trim();
    if (trimmed === "") {
      return;
    }
    const parsed = Number(trimmed);
    if (Number.isFinite(parsed) && parsed >= 0) {
      state.slaLimitMs = parsed;
      renderDynamicViews();
    }
  }

  function setHideResolved(hide: boolean): void {
    state.hideResolved = hide;
    renderDynamicViews();
  }

  function applyTheme(): void {
    const theme = state.nightShift ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", theme);
    document.body.setAttribute("data-theme", theme);
  }

  function setNightShift(enabled: boolean): void {
    state.nightShift = enabled;
    applyTheme();
    renderDynamicViews();
  }

  function resolveAllVisible(): void {
    const visible = getVisibleIncidents();
    visible.forEach((inc) => {
      inc.status = "Resolved";
    });
    renderDynamicViews();
  }

  function resetBoard(): void {
    state.incidents = INITIAL_INCIDENTS.map((inc) => ({ ...inc }));
    state.statusFilter = "All";
    state.severityFilter = "All";
    state.searchQuery = "";
    state.slaLimitMs = 250;
    state.hideResolved = false;
    if (refs) {
      refs.searchInput.value = "";
      refs.slaInput.value = "250";
    }
    renderDynamicViews();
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
      emptyText.textContent = "No incidents match the current filters.";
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

    const isSlaBreach = incident.latencyMs > state.slaLimitMs;
    const slaBadge = document.createElement("span");
    slaBadge.className = isSlaBreach
      ? "badge badge-sla-breach"
      : "badge badge-sla-ok";
    slaBadge.textContent = isSlaBreach ? "SLA Breach" : "Within SLA";

    badges.append(severityBadge, statusBadge, slaBadge);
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

    if (incident.severity !== "Critical") {
      const escalateBtn = document.createElement("button");
      escalateBtn.type = "button";
      escalateBtn.className = "btn btn-danger";
      escalateBtn.textContent = `Escalate ${incident.name}`;
      escalateBtn.addEventListener("click", () =>
        escalateIncident(incident.id)
      );
      actions.appendChild(escalateBtn);
    }

    card.append(header, stats, actions);
    return card;
  }

  function renderDynamicViews(): void {
    if (!refs) {
      return;
    }

    const visibleIncidents = getVisibleIncidents();
    const impactedUsers = visibleIncidents.reduce(
      (sum, inc) => sum + inc.affectedUsers,
      0
    );
    const slaBreaches = visibleIncidents.filter(
      (inc) => inc.latencyMs > state.slaLimitMs
    ).length;
    const criticalOpen = visibleIncidents.filter(
      (inc) => inc.severity === "Critical" && inc.status !== "Resolved"
    ).length;

    refs.filterButtons.forEach((btn, filter) => {
      const isActive = state.statusFilter === filter;
      btn.className = isActive ? "btn btn-active" : "btn";
      btn.setAttribute("aria-pressed", String(isActive));
    });

    if (refs.severitySelect.value !== state.severityFilter) {
      refs.severitySelect.value = state.severityFilter;
    }
    if (
      document.activeElement !== refs.searchInput &&
      refs.searchInput.value !== state.searchQuery
    ) {
      refs.searchInput.value = state.searchQuery;
    }
    if (
      document.activeElement !== refs.slaInput &&
      refs.slaInput.value !== String(state.slaLimitMs)
    ) {
      refs.slaInput.value = String(state.slaLimitMs);
    }
    if (refs.hideResolvedCheckbox.checked !== state.hideResolved) {
      refs.hideResolvedCheckbox.checked = state.hideResolved;
    }
    if (refs.nightShiftCheckbox.checked !== state.nightShift) {
      refs.nightShiftCheckbox.checked = state.nightShift;
    }

    const totalCount = state.incidents.length;
    const resolvedTotalCount = state.incidents.filter(
      (inc) => inc.status === "Resolved"
    ).length;
    const resolvedPct =
      totalCount > 0 ? Math.round((resolvedTotalCount / totalCount) * 100) : 0;

    refs.progressBar.setAttribute("aria-valuenow", String(resolvedTotalCount));
    refs.progressBar.setAttribute("aria-valuemax", String(totalCount));
    refs.progressFill.style.width = `${resolvedPct}%`;
    refs.progressSummary.textContent = `${resolvedTotalCount} / ${totalCount} Resolved (${resolvedPct}%)`;

    refs.metricsSection.replaceChildren(
      createMetricCard("Visible Incidents", String(visibleIncidents.length)),
      createMetricCard("Impacted Users", String(impactedUsers)),
      createMetricCard("SLA Breaches", String(slaBreaches)),
      createMetricCard("Critical Open", String(criticalOpen))
    );

    refs.chartContainer.replaceChildren(createImpactChart(visibleIncidents));

    if (visibleIncidents.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No incidents match the current filters.";
      refs.incidentsContainer.replaceChildren(empty);
    } else {
      const grid = document.createElement("div");
      grid.className = "incidents-grid";
      visibleIncidents.forEach((inc) => {
        grid.appendChild(createIncidentCard(inc));
      });
      refs.incidentsContainer.replaceChildren(grid);
    }
  }

  function mountApp(): void {
    const root = document.getElementById("app");
    if (!root || refs !== null) {
      return;
    }

    const container = document.createElement("main");
    container.className = "board-container";

    const header = document.createElement("header");
    header.className = "board-header";
    const heading = document.createElement("h1");
    heading.textContent = "Incident Operations Board";

    const headerActions = document.createElement("div");
    headerActions.className = "header-actions";

    const nightShiftGroup = document.createElement("label");
    nightShiftGroup.className = "checkbox-group";
    nightShiftGroup.htmlFor = "night-shift";
    const nightShiftCheckbox = document.createElement("input");
    nightShiftCheckbox.id = "night-shift";
    nightShiftCheckbox.type = "checkbox";
    nightShiftCheckbox.checked = state.nightShift;
    nightShiftCheckbox.addEventListener("change", () => {
      setNightShift(nightShiftCheckbox.checked);
    });
    const nightShiftText = document.createElement("span");
    nightShiftText.textContent = "Night shift";
    nightShiftGroup.append(nightShiftCheckbox, nightShiftText);

    const resolveAllBtn = document.createElement("button");
    resolveAllBtn.type = "button";
    resolveAllBtn.className = "btn btn-success";
    resolveAllBtn.textContent = "Resolve All Visible";
    resolveAllBtn.addEventListener("click", resolveAllVisible);

    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "btn";
    resetBtn.textContent = "Reset Board";
    resetBtn.addEventListener("click", resetBoard);

    headerActions.append(nightShiftGroup, resolveAllBtn, resetBtn);
    header.append(heading, headerActions);

    const toolbar = document.createElement("section");
    toolbar.className = "controls-toolbar";
    toolbar.setAttribute("aria-label", "Incident Filters");

    const filterNav = document.createElement("nav");
    filterNav.className = "filter-bar";
    filterNav.setAttribute("aria-label", "Incident Status Filter");
    const filterButtons = new Map<StatusFilter, HTMLButtonElement>();
    STATUS_FILTERS.forEach((filter) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn";
      btn.textContent = filter;
      btn.addEventListener("click", () => setStatusFilter(filter));
      filterButtons.set(filter, btn);
      filterNav.appendChild(btn);
    });

    const controlInputs = document.createElement("div");
    controlInputs.className = "control-inputs";

    const severityGroup = document.createElement("div");
    severityGroup.className = "field-group";
    const severityLabel = document.createElement("label");
    severityLabel.htmlFor = "severity-filter";
    severityLabel.textContent = "Severity";
    const severitySelect = document.createElement("select");
    severitySelect.id = "severity-filter";
    severitySelect.className = "field-select";
    SEVERITY_FILTERS.forEach((severity) => {
      const opt = document.createElement("option");
      opt.value = severity;
      opt.textContent = severity;
      severitySelect.appendChild(opt);
    });
    severitySelect.value = state.severityFilter;
    severitySelect.addEventListener("change", () => {
      const value = severitySelect.value as SeverityFilter;
      setSeverityFilter(value);
    });
    severityGroup.append(severityLabel, severitySelect);

    const searchGroup = document.createElement("div");
    searchGroup.className = "field-group";
    const searchLabel = document.createElement("label");
    searchLabel.htmlFor = "search-incidents";
    searchLabel.textContent = "Search incidents";
    const searchInput = document.createElement("input");
    searchInput.id = "search-incidents";
    searchInput.type = "text";
    searchInput.className = "field-input";
    searchInput.placeholder = "Filter by incident name...";
    searchInput.value = state.searchQuery;
    searchInput.addEventListener("input", () => {
      setSearchQuery(searchInput.value);
    });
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
    slaInput.className = "field-input";
    slaInput.value = String(state.slaLimitMs);
    slaInput.addEventListener("input", () => setSlaLimitMs(slaInput.value));
    slaInput.addEventListener("change", () => setSlaLimitMs(slaInput.value));
    slaGroup.append(slaLabel, slaInput);

    const hideResolvedGroup = document.createElement("label");
    hideResolvedGroup.className = "checkbox-group";
    hideResolvedGroup.htmlFor = "hide-resolved";
    const hideResolvedCheckbox = document.createElement("input");
    hideResolvedCheckbox.id = "hide-resolved";
    hideResolvedCheckbox.type = "checkbox";
    hideResolvedCheckbox.checked = state.hideResolved;
    hideResolvedCheckbox.addEventListener("change", () => {
      setHideResolved(hideResolvedCheckbox.checked);
    });
    const hideResolvedText = document.createElement("span");
    hideResolvedText.textContent = "Hide resolved";
    hideResolvedGroup.append(hideResolvedCheckbox, hideResolvedText);

    controlInputs.append(
      severityGroup,
      searchGroup,
      slaGroup,
      hideResolvedGroup
    );
    toolbar.append(filterNav, controlInputs);

    const metricsSection = document.createElement("section");
    metricsSection.className = "metrics-grid";
    metricsSection.setAttribute("aria-label", "Key Metrics");

    const progressSection = document.createElement("section");
    progressSection.className = "progress-section";
    const progressHeader = document.createElement("div");
    progressHeader.className = "progress-header";
    const progressTitle = document.createElement("h2");
    progressTitle.className = "progress-title";
    progressTitle.textContent = "Resolution Rate";
    const progressSummary = document.createElement("span");
    progressSummary.className = "progress-summary";
    progressHeader.append(progressTitle, progressSummary);

    const progressBar = document.createElement("div");
    progressBar.className = "progress-track";
    progressBar.setAttribute("role", "progressbar");
    progressBar.setAttribute("aria-label", "Resolution Rate");
    progressBar.setAttribute("aria-valuemin", "0");
    progressBar.setAttribute("aria-valuemax", String(state.incidents.length));
    progressBar.setAttribute("aria-valuenow", "0");

    const progressFill = document.createElement("div");
    progressFill.className = "progress-fill";
    progressBar.appendChild(progressFill);
    progressSection.append(progressHeader, progressBar);

    const chartSection = document.createElement("section");
    chartSection.className = "chart-section";
    const chartHeading = document.createElement("h2");
    chartHeading.textContent = "Impact by Incident";
    const chartContainer = document.createElement("div");
    chartSection.append(chartHeading, chartContainer);

    const incidentsSection = document.createElement("section");
    incidentsSection.className = "incidents-section";
    const incidentsHeading = document.createElement("h2");
    incidentsHeading.textContent = "Incidents";
    const incidentsContainer = document.createElement("div");
    incidentsSection.append(incidentsHeading, incidentsContainer);

    container.append(
      header,
      toolbar,
      metricsSection,
      progressSection,
      chartSection,
      incidentsSection
    );

    root.replaceChildren(container);

    refs = {
      filterButtons,
      severitySelect,
      searchInput,
      slaInput,
      hideResolvedCheckbox,
      nightShiftCheckbox,
      metricsSection,
      progressBar,
      progressFill,
      progressSummary,
      chartContainer,
      incidentsContainer,
    };

    applyTheme();
    renderDynamicViews();
  }

  document.addEventListener("DOMContentLoaded", mountApp);
  if (document.readyState !== "loading") {
    mountApp();
  }
})();
