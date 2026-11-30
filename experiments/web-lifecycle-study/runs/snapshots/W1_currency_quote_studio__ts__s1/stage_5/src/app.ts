type Category = "Core" | "AddOn";
type CategoryFilter = "All" | Category;
type CurrencyCode = "USD" | "EUR";
type PlanTier = "Starter" | "Growth" | "Enterprise";

interface QuoteItem {
  id: string;
  name: string;
  category: Category;
  qty: number;
  unitPriceUsd: number;
  active: boolean;
}

interface AppState {
  items: QuoteItem[];
  categoryFilter: CategoryFilter;
  searchQuery: string;
  activeOnly: boolean;
  showEur: boolean;
  annualBilling: boolean;
  planTier: PlanTier;
  budgetUsd: number;
  darkMode: boolean;
}

interface DomRefs {
  metricsGrid: HTMLElement;
  budgetStatusContainer: HTMLDivElement;
  chartWrapper: HTMLDivElement;
  itemsGrid: HTMLDivElement;
  filterButtons: Map<CategoryFilter, HTMLButtonElement>;
  searchInput: HTMLInputElement;
  activeOnlyCheckbox: HTMLInputElement;
  showEurCheckbox: HTMLInputElement;
  annualBillingCheckbox: HTMLInputElement;
  planTierSelect: HTMLSelectElement;
  budgetInput: HTMLInputElement;
  darkModeCheckbox: HTMLInputElement;
}

const INITIAL_ITEMS: QuoteItem[] = [
  {
    id: "analytics-pro",
    name: "Analytics Pro",
    category: "Core",
    qty: 1,
    unitPriceUsd: 400,
    active: true,
  },
  {
    id: "team-seats",
    name: "Team Seats",
    category: "Core",
    qty: 3,
    unitPriceUsd: 100,
    active: true,
  },
  {
    id: "audit-vault",
    name: "Audit Vault",
    category: "AddOn",
    qty: 1,
    unitPriceUsd: 250,
    active: true,
  },
  {
    id: "priority-sla",
    name: "Priority SLA",
    category: "AddOn",
    qty: 1,
    unitPriceUsd: 150,
    active: false,
  },
];

const CATEGORY_FILTERS: readonly CategoryFilter[] = ["All", "Core", "AddOn"];
const PLAN_TIERS: readonly PlanTier[] = ["Starter", "Growth", "Enterprise"];
const PLAN_TIER_MULTIPLIERS: Record<PlanTier, number> = {
  Starter: 1.0,
  Growth: 0.95,
  Enterprise: 0.88,
};
const EUR_RATE = 0.92;
const ANNUAL_DISCOUNT_FACTOR = 0.85;
const SVG_NS = "http://www.w3.org/2000/svg";

const DEFAULT_BUDGET_USD = 1200;

const state: AppState = {
  items: INITIAL_ITEMS.map((item) => ({ ...item })),
  categoryFilter: "All",
  searchQuery: "",
  activeOnly: false,
  showEur: false,
  annualBilling: false,
  planTier: "Starter",
  budgetUsd: DEFAULT_BUDGET_USD,
  darkMode: false,
};

let domRefs: DomRefs | null = null;

function applyTheme(): void {
  document.documentElement.setAttribute(
    "data-theme",
    state.darkMode ? "dark" : "light"
  );
}

function resetState(): void {
  state.items = INITIAL_ITEMS.map((item) => ({ ...item }));
  state.categoryFilter = "All";
  state.searchQuery = "";
  state.activeOnly = false;
  state.showEur = false;
  state.annualBilling = false;
  state.planTier = "Starter";
  state.budgetUsd = DEFAULT_BUDGET_USD;

  if (domRefs) {
    domRefs.searchInput.value = state.searchQuery;
    domRefs.activeOnlyCheckbox.checked = state.activeOnly;
    domRefs.showEurCheckbox.checked = state.showEur;
    domRefs.annualBillingCheckbox.checked = state.annualBilling;
    domRefs.planTierSelect.value = state.planTier;
    domRefs.budgetInput.value = String(state.budgetUsd);
  }

  updateView();
}

function isPlanTier(value: string): value is PlanTier {
  return value === "Starter" || value === "Growth" || value === "Enterprise";
}

function getCombinedMultiplier(): number {
  const tierMultiplier = PLAN_TIER_MULTIPLIERS[state.planTier];
  const annualMultiplier = state.annualBilling ? ANNUAL_DISCOUNT_FACTOR : 1.0;
  return tierMultiplier * annualMultiplier;
}

function round2(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

function toEur(usd: number): number {
  return usd * EUR_RATE;
}

function formatMoney(amount: number, currency: CurrencyCode): string {
  const symbol = currency === "EUR" ? "€" : "$";
  return `${symbol}${amount.toFixed(2)}`;
}

function formatUsd(amount: number): string {
  return formatMoney(amount, "USD");
}

function formatEur(amount: number): string {
  return formatMoney(amount, "EUR");
}

function getDisplayCurrency(): CurrencyCode {
  return state.showEur ? "EUR" : "USD";
}

function convertToDisplay(usd: number): number {
  return state.showEur ? toEur(usd) : usd;
}

function formatDisplay(usd: number): string {
  return formatMoney(convertToDisplay(usd), getDisplayCurrency());
}

function getVisibleItems(): QuoteItem[] {
  const query = state.searchQuery.trim().toLowerCase();
  return state.items.filter((item) => {
    if (state.categoryFilter !== "All" && item.category !== state.categoryFilter) {
      return false;
    }
    if (state.activeOnly && !item.active) {
      return false;
    }
    if (query.length > 0 && !item.name.toLowerCase().includes(query)) {
      return false;
    }
    return true;
  });
}

function getItemContributionUsd(item: QuoteItem): number {
  return item.active ? item.unitPriceUsd * item.qty : 0;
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
  tag: K,
  attrs: Record<string, string>
): SVGElementTagNameMap[K] {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    el.setAttribute(key, value);
  }
  return el;
}

function createMetric(label: string, value: string): HTMLDivElement {
  const card = createEl("div", "metric-card");
  card.setAttribute("data-metric-label", label);
  const labelEl = createEl("span", "metric-label", label);
  const valueEl = createEl("strong", "metric-value", value);
  card.append(labelEl, valueEl);
  return card;
}

function createChart(visibleItems: QuoteItem[]): SVGSVGElement {
  const width = 680;
  const height = 220;
  const paddingLeft = 24;
  const paddingRight = 24;
  const paddingTop = 28;
  const paddingBottom = 42;
  const plotWidth = width - paddingLeft - paddingRight;
  const plotHeight = height - paddingTop - paddingBottom;
  const baselineY = paddingTop + plotHeight;

  const svg = createSvgEl("svg", {
    role: "img",
    "aria-label": "Quote Breakdown",
    viewBox: `0 0 ${width} ${height}`,
    class: "quote-chart",
  });

  const axis = createSvgEl("line", {
    x1: String(paddingLeft),
    y1: String(baselineY),
    x2: String(width - paddingRight),
    y2: String(baselineY),
    class: "chart-axis-line",
  });
  svg.appendChild(axis);

  const count = visibleItems.length;
  if (count === 0) {
    return svg;
  }

  const contributions = visibleItems.map((item) =>
    convertToDisplay(getItemContributionUsd(item))
  );
  const maxVal = Math.max(1, ...contributions);
  const slotWidth = plotWidth / count;
  const barWidth = Math.min(96, Math.max(28, slotWidth * 0.55));
  const currency = getDisplayCurrency();

  visibleItems.forEach((item, index) => {
    const value = contributions[index] ?? 0;
    const barHeight = value > 0 ? Math.max(6, (value / maxVal) * plotHeight) : 0;
    const x = paddingLeft + index * slotWidth + (slotWidth - barWidth) / 2;
    const y = baselineY - barHeight;
    const centerX = x + barWidth / 2;

    const rect = createSvgEl("rect", {
      x: x.toFixed(1),
      y: y.toFixed(1),
      width: barWidth.toFixed(1),
      height: barHeight.toFixed(1),
      rx: "4",
      fill: item.active ? "var(--bar-active)" : "var(--bar-inactive)",
      "data-bar-label": item.name,
      "data-bar-value": value.toFixed(2),
    });

    const valueLabel = createSvgEl("text", {
      x: centerX.toFixed(1),
      y: (y - 8).toFixed(1),
      "text-anchor": "middle",
      class: "chart-value-label",
    });
    valueLabel.textContent = formatMoney(value, currency);

    const nameLabel = createSvgEl("text", {
      x: centerX.toFixed(1),
      y: String(baselineY + 22),
      "text-anchor": "middle",
      class: "chart-label",
    });
    nameLabel.textContent = item.name;

    svg.append(rect, valueLabel, nameLabel);
  });

  return svg;
}

function createItemCard(item: QuoteItem): HTMLElement {
  const card = createEl(
    "article",
    item.active ? "item-card" : "item-card item-card--inactive"
  );

  const top = createEl("div", "item-card-top");
  const title = createEl("h3", "item-name", item.name);
  const badges = createEl("div", "badge-row");
  badges.append(
    createEl("span", "badge badge-category", item.category),
    createEl(
      "span",
      item.active ? "badge badge-active" : "badge badge-inactive",
      item.active ? "Active" : "Inactive"
    )
  );
  top.append(title, badges);

  const details = createEl("div", "item-details");
  const unitCell = createEl("div", "detail-cell");
  unitCell.append(
    createEl("span", "detail-label", "Unit / mo"),
    createEl("span", "detail-value", formatDisplay(item.unitPriceUsd))
  );

  const qtyCell = createEl("div", "detail-cell");
  qtyCell.append(
    createEl("span", "detail-label", "Qty"),
    createEl("span", "detail-value", String(item.qty))
  );

  const subtotalCell = createEl("div", "detail-cell");
  subtotalCell.append(
    createEl("span", "detail-label", "Subtotal"),
    createEl("span", "detail-value", formatDisplay(getItemContributionUsd(item)))
  );

  details.append(unitCell, qtyCell, subtotalCell);

  const actions = createEl("div", "item-actions");

  const incBtn = createEl("button", "btn-secondary", `+ ${item.name}`);
  incBtn.type = "button";
  incBtn.addEventListener("click", () => {
    item.qty += 1;
    updateView();
  });

  const decBtn = createEl("button", "btn-secondary", `- ${item.name}`);
  decBtn.type = "button";
  decBtn.addEventListener("click", () => {
    item.qty = Math.max(1, item.qty - 1);
    updateView();
  });

  const toggleBtn = createEl(
    "button",
    item.active ? "btn-primary" : "btn-secondary",
    `Toggle ${item.name}`
  );
  toggleBtn.type = "button";
  toggleBtn.setAttribute("aria-pressed", String(item.active));
  toggleBtn.addEventListener("click", () => {
    item.active = !item.active;
    updateView();
  });

  actions.append(incBtn, decBtn, toggleBtn);
  card.append(top, details, actions);
  return card;
}

function mountApp(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const container = createEl("main", "studio-container");

  const header = createEl("header", "studio-header");
  const titleBlock = createEl("div");
  titleBlock.append(
    createEl("h1", undefined, "SaaS Quote Studio"),
    createEl(
      "p",
      "studio-subtitle",
      "Configure line items, quantities, and active subscriptions."
    )
  );

  const headerActions = createEl("div", "header-actions");

  const darkModeLabel = createEl("label", "checkbox-label");
  darkModeLabel.htmlFor = "dark-mode-checkbox";
  const darkModeCheckbox = document.createElement("input");
  darkModeCheckbox.id = "dark-mode-checkbox";
  darkModeCheckbox.type = "checkbox";
  darkModeCheckbox.checked = state.darkMode;
  darkModeCheckbox.addEventListener("change", () => {
    state.darkMode = darkModeCheckbox.checked;
    applyTheme();
  });
  darkModeLabel.append(
    darkModeCheckbox,
    createEl("span", undefined, "Dark mode")
  );

  const resetBtn = createEl("button", "btn-secondary", "Reset");
  resetBtn.type = "button";
  resetBtn.addEventListener("click", () => {
    resetState();
  });

  headerActions.append(darkModeLabel, resetBtn);
  header.append(titleBlock, headerActions);

  const metricsGrid = createEl("section", "metrics-grid");
  metricsGrid.setAttribute("aria-label", "Quote Summary");

  const budgetPanel = createEl("section", "panel");
  const budgetHeader = createEl("div", "panel-header");
  budgetHeader.appendChild(createEl("h2", "panel-title", "Billing & Budget Guardrail"));

  const budgetControls = createEl("div", "controls-inputs");

  const annualLabel = createEl("label", "checkbox-label");
  annualLabel.htmlFor = "annual-billing-checkbox";
  const annualBillingCheckbox = document.createElement("input");
  annualBillingCheckbox.id = "annual-billing-checkbox";
  annualBillingCheckbox.type = "checkbox";
  annualBillingCheckbox.checked = state.annualBilling;
  annualBillingCheckbox.addEventListener("change", () => {
    state.annualBilling = annualBillingCheckbox.checked;
    updateView();
  });
  annualLabel.append(
    annualBillingCheckbox,
    createEl("span", undefined, "Annual billing")
  );

  const planTierField = createEl("div", "field-group");
  const planTierLabel = createEl("label", "field-label", "Plan Tier");
  planTierLabel.htmlFor = "plan-tier-select";
  const planTierSelect = createEl("select", "select-input");
  planTierSelect.id = "plan-tier-select";
  for (const tier of PLAN_TIERS) {
    const option = document.createElement("option");
    option.value = tier;
    option.textContent = tier;
    planTierSelect.appendChild(option);
  }
  planTierSelect.value = state.planTier;
  planTierSelect.addEventListener("change", () => {
    if (isPlanTier(planTierSelect.value)) {
      state.planTier = planTierSelect.value;
      updateView();
    }
  });
  planTierField.append(planTierLabel, planTierSelect);

  const budgetField = createEl("div", "field-group");
  const budgetLabel = createEl("label", "field-label", "Budget USD");
  budgetLabel.htmlFor = "budget-usd-input";
  const budgetInput = createEl("input", "number-input");
  budgetInput.id = "budget-usd-input";
  budgetInput.type = "number";
  budgetInput.min = "0";
  budgetInput.step = "50";
  budgetInput.value = String(state.budgetUsd);
  budgetInput.addEventListener("input", () => {
    const parsed = Number.parseFloat(budgetInput.value);
    state.budgetUsd = Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
    updateView();
  });
  budgetField.append(budgetLabel, budgetInput);

  budgetControls.append(planTierField, annualLabel, budgetField);
  budgetHeader.appendChild(budgetControls);

  const budgetStatusContainer = createEl("div");
  budgetPanel.append(budgetHeader, budgetStatusContainer);

  const chartPanel = createEl("section", "panel");
  const chartHeader = createEl("div", "panel-header");
  chartHeader.appendChild(createEl("h2", "panel-title", "Quote Breakdown"));
  const chartWrapper = createEl("div", "chart-wrapper");
  chartPanel.append(chartHeader, chartWrapper);

  const itemsPanel = createEl("section", "panel");
  const itemsHeader = createEl("div", "panel-header");
  itemsHeader.appendChild(createEl("h2", "panel-title", "Line Items"));

  const controlsBar = createEl("div", "controls-bar");

  const filterGroup = createEl("div", "filter-group");
  filterGroup.setAttribute("role", "group");
  filterGroup.setAttribute("aria-label", "Category Filter");

  const filterButtons = new Map<CategoryFilter, HTMLButtonElement>();
  for (const filter of CATEGORY_FILTERS) {
    const btn = createEl("button", "btn-secondary", filter);
    btn.type = "button";
    btn.addEventListener("click", () => {
      state.categoryFilter = filter;
      updateView();
    });
    filterButtons.set(filter, btn);
    filterGroup.appendChild(btn);
  }

  const controlsInputs = createEl("div", "controls-inputs");

  const searchField = createEl("div", "field-group");
  const searchLabel = createEl("label", "field-label", "Search items");
  searchLabel.htmlFor = "search-items-input";
  const searchInput = createEl("input", "text-input");
  searchInput.id = "search-items-input";
  searchInput.type = "text";
  searchInput.placeholder = "Filter by item name...";
  searchInput.value = state.searchQuery;
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value;
    updateView();
  });
  searchField.append(searchLabel, searchInput);

  const activeOnlyLabel = createEl("label", "checkbox-label");
  activeOnlyLabel.htmlFor = "active-only-checkbox";
  const activeOnlyCheckbox = document.createElement("input");
  activeOnlyCheckbox.id = "active-only-checkbox";
  activeOnlyCheckbox.type = "checkbox";
  activeOnlyCheckbox.checked = state.activeOnly;
  activeOnlyCheckbox.addEventListener("change", () => {
    state.activeOnly = activeOnlyCheckbox.checked;
    updateView();
  });
  activeOnlyLabel.append(
    activeOnlyCheckbox,
    createEl("span", undefined, "Active only")
  );

  const showEurLabel = createEl("label", "checkbox-label");
  showEurLabel.htmlFor = "show-eur-checkbox";
  const showEurCheckbox = document.createElement("input");
  showEurCheckbox.id = "show-eur-checkbox";
  showEurCheckbox.type = "checkbox";
  showEurCheckbox.checked = state.showEur;
  showEurCheckbox.addEventListener("change", () => {
    state.showEur = showEurCheckbox.checked;
    updateView();
  });
  showEurLabel.append(
    showEurCheckbox,
    createEl("span", undefined, "Show EUR")
  );

  controlsInputs.append(searchField, activeOnlyLabel, showEurLabel);
  controlsBar.append(filterGroup, controlsInputs);

  const itemsGrid = createEl("div", "items-grid");

  itemsPanel.append(itemsHeader, controlsBar, itemsGrid);
  container.append(header, metricsGrid, budgetPanel, chartPanel, itemsPanel);

  root.replaceChildren(container);

  domRefs = {
    metricsGrid,
    budgetStatusContainer,
    chartWrapper,
    itemsGrid,
    filterButtons,
    searchInput,
    activeOnlyCheckbox,
    showEurCheckbox,
    annualBillingCheckbox,
    planTierSelect,
    budgetInput,
    darkModeCheckbox,
  };

  applyTheme();
  updateView();
}

function updateView(): void {
  if (!domRefs) {
    return;
  }

  const visibleItems = getVisibleItems();
  const activeVisibleCount = visibleItems.filter((item) => item.active).length;
  const rawMonthlyUsd = visibleItems.reduce(
    (sum, item) => sum + getItemContributionUsd(item),
    0
  );
  const combinedMultiplier = getCombinedMultiplier();
  const exactDiscountedUsd = rawMonthlyUsd * combinedMultiplier;
  const discountedMonthlyUsd = round2(exactDiscountedUsd);
  const convertedEur = round2(toEur(exactDiscountedUsd));
  const effectiveDiscountPercent = Math.round((1 - combinedMultiplier) * 100);
  const budgetUsd = state.budgetUsd;
  const isOverBudget = discountedMonthlyUsd > budgetUsd;
  const usagePercent =
    budgetUsd > 0
      ? Math.min(100, Math.max(0, (discountedMonthlyUsd / budgetUsd) * 100))
      : discountedMonthlyUsd > 0
        ? 100
        : 0;

  for (const [filter, btn] of domRefs.filterButtons.entries()) {
    const isSelected = state.categoryFilter === filter;
    btn.className = isSelected ? "btn-primary" : "btn-secondary";
    btn.setAttribute("aria-pressed", String(isSelected));
  }

  domRefs.metricsGrid.replaceChildren(
    createMetric("Active Items", `${activeVisibleCount} / ${visibleItems.length}`),
    createMetric("Monthly USD", formatUsd(discountedMonthlyUsd)),
    createMetric("Converted EUR", formatEur(convertedEur)),
    createMetric("Effective Discount", `${effectiveDiscountPercent}%`)
  );

  const budgetRow = createEl("div", "budget-bar-row");
  const budgetSummary = createEl(
    "span",
    "budget-summary-text",
    `${formatUsd(discountedMonthlyUsd)} of ${formatUsd(budgetUsd)} budget`
  );
  const budgetBadge = createEl(
    "span",
    isOverBudget ? "badge badge-danger" : "badge badge-active",
    isOverBudget ? "Over Budget" : "Within Budget"
  );
  budgetRow.append(budgetSummary, budgetBadge);

  const progressTrack = createEl("div", "progress-track");
  progressTrack.setAttribute("role", "progressbar");
  progressTrack.setAttribute("aria-label", "Budget Usage");
  progressTrack.setAttribute("aria-valuemin", "0");
  progressTrack.setAttribute("aria-valuemax", String(budgetUsd));
  progressTrack.setAttribute("aria-valuenow", String(discountedMonthlyUsd));

  const progressFill = createEl(
    "div",
    isOverBudget ? "progress-fill progress-fill--over" : "progress-fill"
  );
  progressFill.style.width = `${usagePercent.toFixed(1)}%`;
  progressTrack.appendChild(progressFill);

  domRefs.budgetStatusContainer.replaceChildren(budgetRow, progressTrack);

  domRefs.chartWrapper.replaceChildren(createChart(visibleItems));

  if (visibleItems.length === 0) {
    domRefs.itemsGrid.replaceChildren(
      createEl("div", "empty-state", "No line items match the current filters.")
    );
  } else {
    domRefs.itemsGrid.replaceChildren(
      ...visibleItems.map((item) => createItemCard(item))
    );
  }
}

mountApp();
