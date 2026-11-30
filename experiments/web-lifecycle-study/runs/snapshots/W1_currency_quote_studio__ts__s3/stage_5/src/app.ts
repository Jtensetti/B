(function () {
  type Category = "Core" | "AddOn";
  type CategoryFilter = "All" | Category;
  type PlanTier = "Starter" | "Growth" | "Enterprise";

  interface LineItem {
    id: string;
    name: string;
    category: Category;
    qty: number;
    unitPriceUsd: number;
    active: boolean;
  }

  interface AppState {
    items: LineItem[];
    categoryFilter: CategoryFilter;
    searchQuery: string;
    activeOnly: boolean;
    showEur: boolean;
    annualBilling: boolean;
    budgetUsd: number;
    planTier: PlanTier;
    darkMode: boolean;
  }

  const USD_TO_EUR_RATE = 0.92;
  const ANNUAL_DISCOUNT_MULTIPLIER = 0.85;
  const DEFAULT_BUDGET_USD = 1200;
  const PLAN_TIER_MULTIPLIERS: Record<PlanTier, number> = {
    Starter: 1.0,
    Growth: 0.95,
    Enterprise: 0.88,
  };

  function createInitialItems(): LineItem[] {
    return [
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
  }

  const state: AppState = {
    items: createInitialItems(),
    categoryFilter: "All",
    searchQuery: "",
    activeOnly: false,
    showEur: false,
    annualBilling: false,
    budgetUsd: DEFAULT_BUDGET_USD,
    planTier: "Starter",
    darkMode: false,
  };

  let filterButtons: Map<CategoryFilter, HTMLButtonElement> = new Map();
  let metricsSectionEl: HTMLElement | null = null;
  let budgetMountEl: HTMLElement | null = null;
  let chartMountEl: HTMLElement | null = null;
  let itemsMountEl: HTMLElement | null = null;
  let searchInputEl: HTMLInputElement | null = null;
  let activeOnlyCheckboxEl: HTMLInputElement | null = null;
  let showEurCheckboxEl: HTMLInputElement | null = null;
  let annualBillingCheckboxEl: HTMLInputElement | null = null;
  let planTierSelectEl: HTMLSelectElement | null = null;
  let budgetInputEl: HTMLInputElement | null = null;

  function applyTheme(): void {
    const theme = state.darkMode ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", theme);
    document.body.setAttribute("data-theme", theme);
  }

  function resetQuoteState(): void {
    state.items = createInitialItems();
    state.categoryFilter = "All";
    state.searchQuery = "";
    state.activeOnly = false;
    state.showEur = false;
    state.annualBilling = false;
    state.budgetUsd = DEFAULT_BUDGET_USD;
    state.planTier = "Starter";

    if (searchInputEl) {
      searchInputEl.value = state.searchQuery;
    }
    if (activeOnlyCheckboxEl) {
      activeOnlyCheckboxEl.checked = state.activeOnly;
    }
    if (showEurCheckboxEl) {
      showEurCheckboxEl.checked = state.showEur;
    }
    if (annualBillingCheckboxEl) {
      annualBillingCheckboxEl.checked = state.annualBilling;
    }
    if (planTierSelectEl) {
      planTierSelectEl.value = state.planTier;
    }
    if (budgetInputEl) {
      budgetInputEl.value = String(state.budgetUsd);
    }

    updateView();
  }

  function usdToEur(usd: number): number {
    return usd * USD_TO_EUR_RATE;
  }

  function getCombinedDiscountMultiplier(): number {
    const tierMultiplier = PLAN_TIER_MULTIPLIERS[state.planTier];
    const billingMultiplier = state.annualBilling
      ? ANNUAL_DISCOUNT_MULTIPLIER
      : 1.0;
    return tierMultiplier * billingMultiplier;
  }

  function getEffectiveDiscountPercent(): number {
    return Math.round((1 - getCombinedDiscountMultiplier()) * 100);
  }

  function applyDiscounts(usd: number): number {
    return usd * getCombinedDiscountMultiplier();
  }

  function formatUsd(amount: number): string {
    return `$${amount.toFixed(2)}`;
  }

  function formatEur(amount: number): string {
    return `€${amount.toFixed(2)}`;
  }

  function formatDisplayAmount(usdAmount: number): string {
    return state.showEur ? formatEur(usdToEur(usdAmount)) : formatUsd(usdAmount);
  }

  function getDisplayValue(usdAmount: number): number {
    return state.showEur ? usdToEur(usdAmount) : usdAmount;
  }

  function getItemMonthlyUsd(item: LineItem): number {
    return item.active ? item.unitPriceUsd * item.qty : 0;
  }

  function getVisibleItems(): LineItem[] {
    const query = state.searchQuery.trim().toLowerCase();
    return state.items.filter((item) => {
      if (
        state.categoryFilter !== "All" &&
        item.category !== state.categoryFilter
      ) {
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

  function createEl<K extends keyof HTMLElementTagNameMap>(
    tag: K,
    className?: string,
    text?: string
  ): HTMLElementTagNameMap[K] {
    const el = document.createElement(tag);
    if (className) {
      el.className = className;
    }
    if (text !== undefined) {
      el.textContent = text;
    }
    return el;
  }

  function createSvgEl<K extends keyof SVGElementTagNameMap>(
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
    const card = createEl("div", "metric-card");
    card.setAttribute("data-metric-label", label);

    const labelEl = createEl("span", "metric-label", label);
    const valueEl = createEl("strong", "metric-value", value);

    card.append(labelEl, valueEl);
    return card;
  }

  function renderChart(visibleItems: LineItem[]): SVGSVGElement {
    const svgWidth = 640;
    const svgHeight = 220;
    const padTop = 28;
    const padBottom = 42;
    const padLeft = 24;
    const padRight = 24;
    const plotWidth = svgWidth - padLeft - padRight;
    const plotHeight = svgHeight - padTop - padBottom;

    const svg = createSvgEl("svg", {
      class: "chart-svg",
      role: "img",
      "aria-label": "Quote Breakdown",
      viewBox: `0 0 ${svgWidth} ${svgHeight}`,
    });

    const baselineY = padTop + plotHeight;
    svg.appendChild(
      createSvgEl("line", {
        class: "chart-axis",
        x1: String(padLeft),
        y1: String(baselineY),
        x2: String(svgWidth - padRight),
        y2: String(baselineY),
      })
    );

    if (visibleItems.length === 0) {
      const emptyText = createSvgEl("text", {
        class: "chart-label",
        x: String(svgWidth / 2),
        y: String(svgHeight / 2),
        "text-anchor": "middle",
      });
      emptyText.textContent = "No matching items";
      svg.appendChild(emptyText);
      return svg;
    }

    const values = visibleItems.map((item) =>
      getDisplayValue(getItemMonthlyUsd(item))
    );
    const maxVal = Math.max(1, ...values);

    const slotWidth = plotWidth / visibleItems.length;
    const barWidth = Math.min(84, slotWidth * 0.56);

    visibleItems.forEach((item, index) => {
      const usdValue = getItemMonthlyUsd(item);
      const displayValue = getDisplayValue(usdValue);
      const barHeight = (displayValue / maxVal) * plotHeight;
      const x = padLeft + index * slotWidth + (slotWidth - barWidth) / 2;
      const y = baselineY - barHeight;

      const rect = createSvgEl("rect", {
        class: item.active ? "chart-bar" : "chart-bar-inactive",
        x: x.toFixed(1),
        y: y.toFixed(1),
        width: barWidth.toFixed(1),
        height: barHeight.toFixed(1),
        rx: "4",
        "data-bar-label": item.name,
        "data-bar-value": displayValue.toFixed(2),
      });
      svg.appendChild(rect);

      const centerX = x + barWidth / 2;

      const valText = createSvgEl("text", {
        class: "chart-value",
        x: centerX.toFixed(1),
        y: Math.max(14, y - 6).toFixed(1),
        "text-anchor": "middle",
      });
      valText.textContent = formatDisplayAmount(usdValue);
      svg.appendChild(valText);

      const labelText = createSvgEl("text", {
        class: "chart-label",
        x: centerX.toFixed(1),
        y: String(baselineY + 22),
        "text-anchor": "middle",
      });
      labelText.textContent = item.name;
      svg.appendChild(labelText);
    });

    return svg;
  }

  function renderItemCard(item: LineItem): HTMLElement {
    const card = createEl(
      "article",
      item.active ? "item-card" : "item-card is-inactive"
    );

    const header = createEl("div", "item-card-header");
    const nameEl = createEl("h3", "item-name", item.name);

    const badges = createEl("div", "badge-row");
    badges.append(
      createEl("span", "badge badge-category", item.category),
      createEl(
        "span",
        item.active ? "badge badge-active" : "badge badge-inactive",
        item.active ? "Active" : "Inactive"
      )
    );

    header.append(nameEl, badges);

    const details = createEl("div", "item-details");
    const unitLine = createEl(
      "span",
      undefined,
      `Unit price: ${formatDisplayAmount(item.unitPriceUsd)} / mo`
    );
    const qtyLine = createEl("span", undefined, `Quantity: ${item.qty}`);
    const subtotalLine = createEl(
      "span",
      "item-subtotal",
      `Monthly contribution: ${formatDisplayAmount(getItemMonthlyUsd(item))}`
    );
    details.append(unitLine, qtyLine, subtotalLine);

    const actions = createEl("div", "item-actions");

    const incBtn = createEl("button", undefined, `+ ${item.name}`);
    incBtn.type = "button";
    incBtn.addEventListener("click", () => {
      item.qty += 1;
      updateView();
    });

    const decBtn = createEl("button", undefined, `- ${item.name}`);
    decBtn.type = "button";
    decBtn.addEventListener("click", () => {
      item.qty = Math.max(1, item.qty - 1);
      updateView();
    });

    const toggleBtn = createEl("button", undefined, `Toggle ${item.name}`);
    toggleBtn.type = "button";
    toggleBtn.addEventListener("click", () => {
      item.active = !item.active;
      updateView();
    });

    actions.append(incBtn, decBtn, toggleBtn);
    card.append(header, details, actions);
    return card;
  }

  function renderBudgetPanel(discountedMonthlyUsd: number): HTMLElement {
    const panel = createEl("section", "budget-panel");
    const overBudget = discountedMonthlyUsd > state.budgetUsd;

    const effectiveDiscount = getEffectiveDiscountPercent();
    const header = createEl("div", "budget-header");
    const summary = createEl(
      "span",
      "budget-summary",
      `Budget Usage: ${formatUsd(discountedMonthlyUsd)} of ${formatUsd(state.budgetUsd)}${effectiveDiscount > 0 ? ` (${effectiveDiscount}% effective discount applied)` : ""}`
    );
    const statusBadge = createEl(
      "span",
      overBudget ? "badge badge-danger" : "badge badge-active",
      overBudget ? "Over Budget" : "Within Budget"
    );
    header.append(summary, statusBadge);

    const pct =
      state.budgetUsd > 0
        ? Math.min(100, (discountedMonthlyUsd / state.budgetUsd) * 100)
        : discountedMonthlyUsd > 0
          ? 100
          : 0;

    const progressBar = createEl("div", "progress-track");
    progressBar.setAttribute("role", "progressbar");
    progressBar.setAttribute("aria-label", "Budget Usage");
    progressBar.setAttribute("aria-valuemin", "0");
    progressBar.setAttribute(
      "aria-valuenow",
      String(Number(discountedMonthlyUsd.toFixed(2)))
    );
    progressBar.setAttribute("aria-valuemax", String(state.budgetUsd));

    const fill = createEl(
      "div",
      overBudget ? "progress-fill is-over" : "progress-fill"
    );
    fill.style.width = `${pct.toFixed(1)}%`;
    progressBar.appendChild(fill);

    panel.append(header, progressBar);
    return panel;
  }

  function updateView(): void {
    const visibleItems = getVisibleItems();
    const activeVisibleCount = visibleItems.filter((item) => item.active).length;
    const rawMonthlyUsd = visibleItems.reduce(
      (sum, item) => sum + getItemMonthlyUsd(item),
      0
    );
    const discountedMonthlyUsd = applyDiscounts(rawMonthlyUsd);
    const effectiveDiscountPct = getEffectiveDiscountPercent();

    for (const [category, btn] of filterButtons.entries()) {
      btn.setAttribute(
        "aria-pressed",
        state.categoryFilter === category ? "true" : "false"
      );
    }

    if (metricsSectionEl) {
      metricsSectionEl.replaceChildren(
        createMetricCard(
          "Active Items",
          `${activeVisibleCount} / ${visibleItems.length}`
        ),
        createMetricCard("Monthly USD", formatUsd(discountedMonthlyUsd)),
        createMetricCard(
          "Converted EUR",
          formatEur(usdToEur(discountedMonthlyUsd))
        ),
        createMetricCard("Effective Discount", `${effectiveDiscountPct}%`)
      );
    }

    if (budgetMountEl) {
      budgetMountEl.replaceChildren(renderBudgetPanel(discountedMonthlyUsd));
    }

    if (chartMountEl) {
      chartMountEl.replaceChildren(renderChart(visibleItems));
    }

    if (itemsMountEl) {
      if (visibleItems.length === 0) {
        itemsMountEl.replaceChildren(
          createEl("div", "empty-state", "No line items match your current filters.")
        );
      } else {
        const itemsGrid = createEl("div", "items-grid");
        for (const item of visibleItems) {
          itemsGrid.appendChild(renderItemCard(item));
        }
        itemsMountEl.replaceChildren(itemsGrid);
      }
    }
  }

  function mountApp(): void {
    const root = document.getElementById("app");
    if (!root) {
      return;
    }

    const container = createEl("main", "studio-container");

    const header = createEl("header", "studio-header");
    const titleWrap = createEl("div");
    titleWrap.append(
      createEl("h1", undefined, "SaaS Quote Studio"),
      createEl(
        "p",
        "studio-subtitle",
        "Configure SaaS quote line items and review monthly USD totals."
      )
    );
    const headerActions = createEl("div", "header-actions");

    const darkModeLabel = createEl("label", "checkbox-label");
    darkModeLabel.htmlFor = "dark-mode-checkbox";
    const darkModeCheckbox = createEl("input");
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

    const resetBtn = createEl("button", undefined, "Reset");
    resetBtn.type = "button";
    resetBtn.addEventListener("click", () => {
      resetQuoteState();
    });

    headerActions.append(darkModeLabel, resetBtn);
    header.append(titleWrap, headerActions);

    const controlsBar = createEl("section", "controls-bar");

    const filterGroup = createEl("div", "filter-group");
    filterGroup.setAttribute("role", "group");
    filterGroup.setAttribute("aria-label", "Category filter");

    filterButtons = new Map();
    const filters: CategoryFilter[] = ["All", "Core", "AddOn"];
    for (const category of filters) {
      const btn = createEl("button", undefined, category);
      btn.type = "button";
      btn.setAttribute(
        "aria-pressed",
        state.categoryFilter === category ? "true" : "false"
      );
      btn.addEventListener("click", () => {
        state.categoryFilter = category;
        updateView();
      });
      filterButtons.set(category, btn);
      filterGroup.appendChild(btn);
    }

    const searchControls = createEl("div", "search-controls");

    const searchField = createEl("div", "field-group");
    const searchLabel = createEl("label", "field-label", "Search items");
    searchLabel.htmlFor = "search-items-input";
    const searchInput = createEl("input", "text-input");
    searchInput.id = "search-items-input";
    searchInput.type = "text";
    searchInput.placeholder = "Filter by name...";
    searchInput.value = state.searchQuery;
    searchInput.addEventListener("input", () => {
      state.searchQuery = searchInput.value;
      updateView();
    });
    searchInputEl = searchInput;
    searchField.append(searchLabel, searchInput);

    const activeOnlyLabel = createEl("label", "checkbox-label");
    activeOnlyLabel.htmlFor = "active-only-checkbox";
    const activeOnlyCheckbox = createEl("input");
    activeOnlyCheckbox.id = "active-only-checkbox";
    activeOnlyCheckbox.type = "checkbox";
    activeOnlyCheckbox.checked = state.activeOnly;
    activeOnlyCheckbox.addEventListener("change", () => {
      state.activeOnly = activeOnlyCheckbox.checked;
      updateView();
    });
    activeOnlyCheckboxEl = activeOnlyCheckbox;
    activeOnlyLabel.append(
      activeOnlyCheckbox,
      createEl("span", undefined, "Active only")
    );

    const showEurLabel = createEl("label", "checkbox-label");
    showEurLabel.htmlFor = "show-eur-checkbox";
    const showEurCheckbox = createEl("input");
    showEurCheckbox.id = "show-eur-checkbox";
    showEurCheckbox.type = "checkbox";
    showEurCheckbox.checked = state.showEur;
    showEurCheckbox.addEventListener("change", () => {
      state.showEur = showEurCheckbox.checked;
      updateView();
    });
    showEurCheckboxEl = showEurCheckbox;
    showEurLabel.append(
      showEurCheckbox,
      createEl("span", undefined, "Show EUR")
    );

    const annualBillingLabel = createEl("label", "checkbox-label");
    annualBillingLabel.htmlFor = "annual-billing-checkbox";
    const annualBillingCheckbox = createEl("input");
    annualBillingCheckbox.id = "annual-billing-checkbox";
    annualBillingCheckbox.type = "checkbox";
    annualBillingCheckbox.checked = state.annualBilling;
    annualBillingCheckbox.addEventListener("change", () => {
      state.annualBilling = annualBillingCheckbox.checked;
      updateView();
    });
    annualBillingCheckboxEl = annualBillingCheckbox;
    annualBillingLabel.append(
      annualBillingCheckbox,
      createEl("span", undefined, "Annual billing")
    );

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
      const parsed = parseFloat(budgetInput.value);
      state.budgetUsd = Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
      updateView();
    });
    budgetInputEl = budgetInput;
    budgetField.append(budgetLabel, budgetInput);

    const planTierField = createEl("div", "field-group");
    const planTierLabel = createEl("label", "field-label", "Plan Tier");
    planTierLabel.htmlFor = "plan-tier-select";
    const planTierSelect = createEl("select", "select-input");
    planTierSelect.id = "plan-tier-select";
    const planTiers: PlanTier[] = ["Starter", "Growth", "Enterprise"];
    for (const tier of planTiers) {
      const option = createEl("option", undefined, tier);
      option.value = tier;
      if (tier === state.planTier) {
        option.selected = true;
      }
      planTierSelect.appendChild(option);
    }
    planTierSelect.addEventListener("change", () => {
      const selected = planTierSelect.value;
      if (
        selected === "Starter" ||
        selected === "Growth" ||
        selected === "Enterprise"
      ) {
        state.planTier = selected;
        updateView();
      }
    });
    planTierSelectEl = planTierSelect;
    planTierField.append(planTierLabel, planTierSelect);

    searchControls.append(
      searchField,
      activeOnlyLabel,
      showEurLabel,
      annualBillingLabel,
      planTierField,
      budgetField
    );
    controlsBar.append(filterGroup, searchControls);

    metricsSectionEl = createEl("section", "metrics-grid");
    budgetMountEl = createEl("div");

    const chartPanel = createEl("section", "chart-panel");
    chartPanel.appendChild(createEl("h2", "section-title", "Quote Breakdown"));
    chartMountEl = createEl("div");
    chartPanel.appendChild(chartMountEl);

    const itemsSection = createEl("section");
    itemsSection.appendChild(createEl("h2", "section-title", "Line Items"));
    itemsMountEl = createEl("div");
    itemsSection.appendChild(itemsMountEl);

    container.append(
      header,
      controlsBar,
      metricsSectionEl,
      budgetMountEl,
      chartPanel,
      itemsSection
    );

    root.replaceChildren(container);
    applyTheme();
    updateView();
  }

  mountApp();
})();
