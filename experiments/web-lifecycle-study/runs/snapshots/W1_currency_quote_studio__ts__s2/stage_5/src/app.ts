type Category = "Core" | "AddOn";
type CategoryFilter = "All" | Category;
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
  budgetUsd: number;
  planTier: PlanTier;
  darkMode: boolean;
}

interface DomRefs {
  filterButtons: Map<CategoryFilter, HTMLButtonElement>;
  searchInput: HTMLInputElement;
  budgetInput: HTMLInputElement;
  planTierSelect: HTMLSelectElement;
  activeOnlyCheckbox: HTMLInputElement;
  showEurCheckbox: HTMLInputElement;
  annualBillingCheckbox: HTMLInputElement;
  darkModeCheckbox: HTMLInputElement;
  metricsSection: HTMLElement;
  budgetContainer: HTMLElement;
  chartContainer: HTMLElement;
  itemsContainer: HTMLElement;
}

const USD_TO_EUR = 0.92;
const ANNUAL_DISCOUNT_MULTIPLIER = 0.85;
const DEFAULT_BUDGET_USD = 1200;

const PLAN_TIERS: readonly PlanTier[] = ["Starter", "Growth", "Enterprise"];

const PLAN_TIER_MULTIPLIERS: Record<PlanTier, number> = {
  Starter: 1.0,
  Growth: 0.95,
  Enterprise: 0.88,
};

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

const CATEGORIES: readonly CategoryFilter[] = ["All", "Core", "AddOn"];

const state: AppState = {
  items: INITIAL_ITEMS.map((item) => ({ ...item })),
  categoryFilter: "All",
  searchQuery: "",
  activeOnly: false,
  showEur: false,
  annualBilling: false,
  budgetUsd: DEFAULT_BUDGET_USD,
  planTier: "Starter",
  darkMode: false,
};

let domRefs: DomRefs | null = null;

function roundCents(amount: number): number {
  return Math.round((amount + Number.EPSILON) * 100) / 100;
}

function getCombinedMultiplier(): number {
  const tierMultiplier = PLAN_TIER_MULTIPLIERS[state.planTier];
  const billingMultiplier = state.annualBilling ? ANNUAL_DISCOUNT_MULTIPLIER : 1;
  return tierMultiplier * billingMultiplier;
}

function getEffectiveDiscountPercent(): number {
  return Math.round((1 - getCombinedMultiplier()) * 100);
}

function toEur(usdAmount: number): number {
  return usdAmount * USD_TO_EUR;
}

function formatUsd(amount: number): string {
  return `$${amount.toFixed(2)}`;
}

function formatEur(amount: number): string {
  return `€${amount.toFixed(2)}`;
}

function formatDisplayMoney(usdAmount: number): string {
  return state.showEur ? formatEur(toEur(usdAmount)) : formatUsd(usdAmount);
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

function getItemBaseMonthlyUsd(item: QuoteItem): number {
  return item.active ? item.unitPriceUsd * item.qty : 0;
}

function getItemEffectiveMonthlyUsd(item: QuoteItem): number {
  return getItemBaseMonthlyUsd(item) * getCombinedMultiplier();
}

function getItemDisplayValue(item: QuoteItem): number {
  const usd = getItemEffectiveMonthlyUsd(item);
  return state.showEur ? toEur(usd) : usd;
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

function createMetricCard(label: string, value: string): HTMLElement {
  const card = createElement("div", "metric-card");
  card.setAttribute("data-metric-label", label);
  const labelEl = createElement("span", "metric-label", label);
  const valueEl = createElement("strong", "metric-value", value);
  card.append(labelEl, valueEl);
  return card;
}

function formatChartAmount(val: number): string {
  return state.showEur ? formatEur(val) : formatUsd(val);
}

function applyTheme(): void {
  document.documentElement.setAttribute(
    "data-theme",
    state.darkMode ? "dark" : "light"
  );
}

function resetQuoteState(): void {
  state.items = INITIAL_ITEMS.map((item) => ({ ...item }));
  state.categoryFilter = "All";
  state.searchQuery = "";
  state.activeOnly = false;
  state.showEur = false;
  state.annualBilling = false;
  state.budgetUsd = DEFAULT_BUDGET_USD;
  state.planTier = "Starter";
  if (domRefs) {
    domRefs.budgetInput.value = String(DEFAULT_BUDGET_USD);
  }
  renderDynamic();
}

function renderBudgetGuardrail(monthlyUsd: number): HTMLElement {
  const container = createElement("div");
  const isOverBudget = monthlyUsd > state.budgetUsd;
  const roundedUsage = roundCents(monthlyUsd);
  const ratio =
    state.budgetUsd > 0
      ? Math.min(100, (roundedUsage / state.budgetUsd) * 100)
      : roundedUsage > 0
        ? 100
        : 0;

  const header = createElement("div", "budget-header");
  const title = createElement("h2", "panel-title", "Budget Guardrail");
  title.style.marginBottom = "0";

  const meta = createElement("div", "budget-meta");
  const summaryText = createElement(
    "span",
    undefined,
    `${formatUsd(roundedUsage)} / ${formatUsd(state.budgetUsd)}`
  );
  const statusBadge = createElement(
    "span",
    `badge ${isOverBudget ? "badge-danger" : "badge-active"}`,
    isOverBudget ? "Over Budget" : "Within Budget"
  );
  meta.append(summaryText, statusBadge);
  header.append(title, meta);

  const progressTrack = createElement("div", "progress-track");
  progressTrack.setAttribute("role", "progressbar");
  progressTrack.setAttribute("aria-label", "Budget Usage");
  progressTrack.setAttribute("aria-valuemin", "0");
  progressTrack.setAttribute("aria-valuemax", String(state.budgetUsd));
  progressTrack.setAttribute("aria-valuenow", String(roundedUsage));

  const progressFill = createElement(
    "div",
    isOverBudget ? "progress-fill progress-fill-danger" : "progress-fill"
  );
  progressFill.style.width = `${ratio.toFixed(1)}%`;
  progressTrack.appendChild(progressFill);

  container.append(header, progressTrack);
  return container;
}

function renderBarChart(visibleItems: QuoteItem[]): SVGSVGElement {
  const width = 680;
  const height = 240;
  const padLeft = 64;
  const padRight = 24;
  const padTop = 28;
  const padBottom = 46;
  const plotWidth = width - padLeft - padRight;
  const plotHeight = height - padTop - padBottom;

  const svg = createSvgElement("svg", {
    class: "chart-svg",
    role: "img",
    "aria-label": "Quote Breakdown",
    viewBox: `0 0 ${width} ${height}`,
    width: String(width),
    height: String(height),
  });

  const values = visibleItems.map((item) => getItemDisplayValue(item));
  const maxVal = Math.max(100, ...values);
  const baselineY = padTop + plotHeight;

  svg.appendChild(
    createSvgElement("line", {
      x1: String(padLeft),
      y1: String(baselineY),
      x2: String(width - padRight),
      y2: String(baselineY),
      stroke: "var(--chart-grid)",
      "stroke-width": "1",
    })
  );

  const maxLabel = createSvgElement("text", {
    x: String(padLeft - 8),
    y: String(padTop + 4),
    "text-anchor": "end",
    "font-size": "11",
    fill: "var(--chart-label)",
  });
  maxLabel.textContent = formatChartAmount(maxVal);
  svg.appendChild(maxLabel);

  const zeroLabel = createSvgElement("text", {
    x: String(padLeft - 8),
    y: String(baselineY + 4),
    "text-anchor": "end",
    "font-size": "11",
    fill: "var(--chart-label)",
  });
  zeroLabel.textContent = state.showEur ? "€0" : "$0";
  svg.appendChild(zeroLabel);

  if (visibleItems.length === 0) {
    const emptyText = createSvgElement("text", {
      x: String(padLeft + plotWidth / 2),
      y: String(padTop + plotHeight / 2),
      "text-anchor": "middle",
      "font-size": "13",
      fill: "var(--chart-label)",
    });
    emptyText.textContent = "No matching items";
    svg.appendChild(emptyText);
    return svg;
  }

  const slotWidth = plotWidth / visibleItems.length;
  const barWidth = Math.min(84, slotWidth * 0.56);

  visibleItems.forEach((item, index) => {
    const val = getItemDisplayValue(item);
    const barHeight = maxVal > 0 ? (val / maxVal) * plotHeight : 0;
    const x = padLeft + index * slotWidth + (slotWidth - barWidth) / 2;
    const y = baselineY - barHeight;

    const rect = createSvgElement("rect", {
      x: x.toFixed(1),
      y: y.toFixed(1),
      width: barWidth.toFixed(1),
      height: barHeight.toFixed(1),
      rx: "4",
      fill: item.active ? "var(--chart-bar-active)" : "var(--chart-bar-inactive)",
      "data-bar-label": item.name,
      "data-bar-value": val.toFixed(2),
    });
    svg.appendChild(rect);

    const valText = createSvgElement("text", {
      x: (x + barWidth / 2).toFixed(1),
      y: Math.max(14, y - 6).toFixed(1),
      "text-anchor": "middle",
      "font-size": "11",
      "font-weight": "600",
      fill: "var(--chart-text)",
    });
    valText.textContent = formatChartAmount(val);
    svg.appendChild(valText);

    const nameText = createSvgElement("text", {
      x: (x + barWidth / 2).toFixed(1),
      y: String(baselineY + 20),
      "text-anchor": "middle",
      "font-size": "12",
      fill: "var(--chart-label)",
    });
    nameText.textContent = item.name;
    svg.appendChild(nameText);
  });

  return svg;
}

function updateItemQty(id: string, delta: number): void {
  const item = state.items.find((entry) => entry.id === id);
  if (!item) {
    return;
  }
  item.qty = Math.max(1, item.qty + delta);
  renderDynamic();
}

function toggleItemActive(id: string): void {
  const item = state.items.find((entry) => entry.id === id);
  if (!item) {
    return;
  }
  item.active = !item.active;
  renderDynamic();
}

function setCategoryFilter(category: CategoryFilter): void {
  state.categoryFilter = category;
  renderDynamic();
}

function renderItemCard(item: QuoteItem): HTMLElement {
  const card = createElement(
    "article",
    item.active ? "item-card" : "item-card item-card-inactive"
  );

  const header = createElement("div", "item-header");
  const title = createElement("h3", "item-title", item.name);

  const badgeRow = createElement("div", "badge-row");
  const catBadge = createElement(
    "span",
    `badge ${item.category === "Core" ? "badge-core" : "badge-addon"}`,
    item.category
  );
  const statusBadge = createElement(
    "span",
    `badge ${item.active ? "badge-active" : "badge-inactive"}`,
    item.active ? "Active" : "Inactive"
  );
  badgeRow.append(catBadge, statusBadge);
  header.append(title, badgeRow);

  const details = createElement("div", "item-details");
  const unitLine = createElement(
    "span",
    undefined,
    `Unit Price: ${formatDisplayMoney(item.unitPriceUsd)} / mo`
  );
  const qtyLine = createElement("span", undefined, `Quantity: ${item.qty}`);
  const subtotal = createElement(
    "div",
    "item-subtotal",
    `Monthly Contribution: ${formatDisplayMoney(getItemEffectiveMonthlyUsd(item))}`
  );
  details.append(unitLine, qtyLine, subtotal);

  const actions = createElement("div", "item-actions");

  const incBtn = createElement("button", "btn", `+ ${item.name}`);
  incBtn.type = "button";
  incBtn.addEventListener("click", () => updateItemQty(item.id, 1));

  const decBtn = createElement("button", "btn", `- ${item.name}`);
  decBtn.type = "button";
  decBtn.addEventListener("click", () => updateItemQty(item.id, -1));

  const toggleBtn = createElement(
    "button",
    item.active ? "btn" : "btn btn-primary",
    `Toggle ${item.name}`
  );
  toggleBtn.type = "button";
  toggleBtn.addEventListener("click", () => toggleItemActive(item.id));

  actions.append(incBtn, decBtn, toggleBtn);
  card.append(header, details, actions);
  return card;
}

function createCheckboxControl(
  id: string,
  label: string,
  checked: boolean,
  onChange: (nextChecked: boolean) => void
): { wrapper: HTMLLabelElement; input: HTMLInputElement } {
  const wrapper = createElement("label", "checkbox-label");
  wrapper.htmlFor = id;
  const input = createElement("input", "checkbox-input");
  input.id = id;
  input.type = "checkbox";
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  const text = createElement("span", undefined, label);
  wrapper.append(input, text);
  return { wrapper, input };
}

function mountShell(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const shell = createElement("main", "studio-shell");

  // Header
  const header = createElement("header", "studio-header");
  const titleGroup = createElement("div");
  const h1 = createElement("h1", undefined, "SaaS Quote Studio");
  const subtitle = createElement(
    "p",
    "studio-subtitle",
    "Configure line items, plan tier, billing cadence, currency, and budget guardrails."
  );
  titleGroup.append(h1, subtitle);

  const filterBar = createElement("nav", "filter-bar");
  filterBar.setAttribute("aria-label", "Category Filter");
  const filterButtons = new Map<CategoryFilter, HTMLButtonElement>();
  for (const cat of CATEGORIES) {
    const btn = createElement("button", "btn", cat);
    btn.type = "button";
    btn.addEventListener("click", () => setCategoryFilter(cat));
    filterButtons.set(cat, btn);
    filterBar.appendChild(btn);
  }

  const resetBtn = createElement("button", "btn", "Reset");
  resetBtn.type = "button";
  resetBtn.addEventListener("click", () => resetQuoteState());
  filterBar.appendChild(resetBtn);

  header.append(titleGroup, filterBar);

  // Controls bar (persistent so inputs keep focus)
  const controlsBar = createElement("section", "controls-bar");
  controlsBar.setAttribute("aria-label", "Quote Controls");

  const searchField = createElement("div", "control-field");
  const searchLabel = createElement("label", "control-label", "Search items");
  searchLabel.htmlFor = "search-items";
  const searchInput = createElement("input", "text-input");
  searchInput.id = "search-items";
  searchInput.type = "text";
  searchInput.placeholder = "Filter by item name...";
  searchInput.value = state.searchQuery;
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value;
    renderDynamic();
  });
  searchField.append(searchLabel, searchInput);

  const planTierField = createElement("div", "control-field control-field-compact");
  const planTierLabel = createElement("label", "control-label", "Plan Tier");
  planTierLabel.htmlFor = "plan-tier";
  const planTierSelect = createElement("select", "select-input");
  planTierSelect.id = "plan-tier";
  for (const tier of PLAN_TIERS) {
    const opt = createElement("option", undefined, tier);
    opt.value = tier;
    planTierSelect.appendChild(opt);
  }
  planTierSelect.value = state.planTier;
  planTierSelect.addEventListener("change", () => {
    const selected = planTierSelect.value as PlanTier;
    if (selected in PLAN_TIER_MULTIPLIERS) {
      state.planTier = selected;
      renderDynamic();
    }
  });
  planTierField.append(planTierLabel, planTierSelect);

  const budgetField = createElement("div", "control-field control-field-compact");
  const budgetLabel = createElement("label", "control-label", "Budget USD");
  budgetLabel.htmlFor = "budget-usd";
  const budgetInput = createElement("input", "text-input");
  budgetInput.id = "budget-usd";
  budgetInput.type = "number";
  budgetInput.min = "0";
  budgetInput.step = "50";
  budgetInput.value = String(state.budgetUsd);
  budgetInput.addEventListener("input", () => {
    const parsed = Number(budgetInput.value);
    state.budgetUsd = Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
    renderDynamic();
  });
  budgetField.append(budgetLabel, budgetInput);

  const activeOnlyCtrl = createCheckboxControl(
    "active-only",
    "Active only",
    state.activeOnly,
    (checked) => {
      state.activeOnly = checked;
      renderDynamic();
    }
  );

  const showEurCtrl = createCheckboxControl(
    "show-eur",
    "Show EUR",
    state.showEur,
    (checked) => {
      state.showEur = checked;
      renderDynamic();
    }
  );

  const annualBillingCtrl = createCheckboxControl(
    "annual-billing",
    "Annual billing",
    state.annualBilling,
    (checked) => {
      state.annualBilling = checked;
      renderDynamic();
    }
  );

  const darkModeCtrl = createCheckboxControl(
    "dark-mode",
    "Dark mode",
    state.darkMode,
    (checked) => {
      state.darkMode = checked;
      applyTheme();
      renderDynamic();
    }
  );

  controlsBar.append(
    searchField,
    planTierField,
    budgetField,
    activeOnlyCtrl.wrapper,
    showEurCtrl.wrapper,
    annualBillingCtrl.wrapper,
    darkModeCtrl.wrapper
  );

  // Metrics
  const metricsSection = createElement("section", "metrics-grid");
  metricsSection.setAttribute("aria-label", "Quote Metrics");

  // Budget guardrail
  const budgetPanel = createElement("section", "panel");
  const budgetContainer = createElement("div");
  budgetPanel.appendChild(budgetContainer);

  // Chart
  const chartPanel = createElement("section", "panel");
  chartPanel.appendChild(createElement("h2", "panel-title", "Quote Breakdown"));
  const chartContainer = createElement("div", "chart-container");
  chartPanel.appendChild(chartContainer);

  // Items
  const itemsSection = createElement("section");
  itemsSection.setAttribute("aria-label", "Line Items");
  const itemsContainer = createElement("div");
  itemsSection.appendChild(itemsContainer);

  shell.append(
    header,
    controlsBar,
    metricsSection,
    budgetPanel,
    chartPanel,
    itemsSection
  );
  root.replaceChildren(shell);

  domRefs = {
    filterButtons,
    searchInput,
    budgetInput,
    planTierSelect,
    activeOnlyCheckbox: activeOnlyCtrl.input,
    showEurCheckbox: showEurCtrl.input,
    annualBillingCheckbox: annualBillingCtrl.input,
    darkModeCheckbox: darkModeCtrl.input,
    metricsSection,
    budgetContainer,
    chartContainer,
    itemsContainer,
  };
}

function renderDynamic(): void {
  if (!domRefs) {
    mountShell();
  }
  if (!domRefs) {
    return;
  }

  applyTheme();

  for (const [cat, btn] of domRefs.filterButtons.entries()) {
    btn.setAttribute("aria-pressed", String(state.categoryFilter === cat));
  }

  if (domRefs.searchInput.value !== state.searchQuery) {
    domRefs.searchInput.value = state.searchQuery;
  }
  if (domRefs.planTierSelect.value !== state.planTier) {
    domRefs.planTierSelect.value = state.planTier;
  }
  if (domRefs.activeOnlyCheckbox.checked !== state.activeOnly) {
    domRefs.activeOnlyCheckbox.checked = state.activeOnly;
  }
  if (domRefs.showEurCheckbox.checked !== state.showEur) {
    domRefs.showEurCheckbox.checked = state.showEur;
  }
  if (domRefs.annualBillingCheckbox.checked !== state.annualBilling) {
    domRefs.annualBillingCheckbox.checked = state.annualBilling;
  }
  if (domRefs.darkModeCheckbox.checked !== state.darkMode) {
    domRefs.darkModeCheckbox.checked = state.darkMode;
  }

  const visibleItems = getVisibleItems();
  const activeVisibleCount = visibleItems.filter((item) => item.active).length;
  const rawMonthlyUsdTotal = visibleItems.reduce(
    (sum, item) => sum + getItemBaseMonthlyUsd(item),
    0
  );
  const unroundedMonthlyUsd = rawMonthlyUsdTotal * getCombinedMultiplier();
  const monthlyUsdTotal = roundCents(unroundedMonthlyUsd);
  const monthlyEurTotal = roundCents(toEur(unroundedMonthlyUsd));
  const effectiveDiscountPct = getEffectiveDiscountPercent();

  domRefs.metricsSection.replaceChildren(
    createMetricCard("Active Items", `${activeVisibleCount} / ${visibleItems.length}`),
    createMetricCard("Monthly USD", formatUsd(monthlyUsdTotal)),
    createMetricCard("Converted EUR", formatEur(monthlyEurTotal)),
    createMetricCard("Effective Discount", `${effectiveDiscountPct}%`)
  );

  domRefs.budgetContainer.replaceChildren(renderBudgetGuardrail(monthlyUsdTotal));
  domRefs.chartContainer.replaceChildren(renderBarChart(visibleItems));

  if (visibleItems.length === 0) {
    domRefs.itemsContainer.replaceChildren(
      createElement("div", "empty-state", "No line items match the current filters.")
    );
  } else {
    const itemsGrid = createElement("div", "items-grid");
    for (const item of visibleItems) {
      itemsGrid.appendChild(renderItemCard(item));
    }
    domRefs.itemsContainer.replaceChildren(itemsGrid);
  }
}

mountShell();
renderDynamic();
