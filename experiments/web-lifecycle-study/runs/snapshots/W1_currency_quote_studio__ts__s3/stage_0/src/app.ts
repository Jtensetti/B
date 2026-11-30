(function () {
  type Category = "Core" | "AddOn";
  type CategoryFilter = "All" | Category;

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
  }

  const state: AppState = {
    items: [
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
    ],
    categoryFilter: "All",
  };

  function formatUsd(amount: number): string {
    return `$${amount.toFixed(2)}`;
  }

  function getItemMonthlyUsd(item: LineItem): number {
    return item.active ? item.unitPriceUsd * item.qty : 0;
  }

  function getVisibleItems(): LineItem[] {
    if (state.categoryFilter === "All") {
      return state.items;
    }
    return state.items.filter((item) => item.category === state.categoryFilter);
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

    const values = visibleItems.map(getItemMonthlyUsd);
    const maxVal = Math.max(1, ...values);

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

    const count = Math.max(1, visibleItems.length);
    const slotWidth = plotWidth / count;
    const barWidth = Math.min(84, slotWidth * 0.56);

    visibleItems.forEach((item, index) => {
      const value = getItemMonthlyUsd(item);
      const barHeight = (value / maxVal) * plotHeight;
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
        "data-bar-value": value.toFixed(2),
      });
      svg.appendChild(rect);

      const centerX = x + barWidth / 2;

      const valText = createSvgEl("text", {
        class: "chart-value",
        x: centerX.toFixed(1),
        y: Math.max(14, y - 6).toFixed(1),
        "text-anchor": "middle",
      });
      valText.textContent = formatUsd(value);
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
      `Unit price: ${formatUsd(item.unitPriceUsd)} / mo`
    );
    const qtyLine = createEl("span", undefined, `Quantity: ${item.qty}`);
    const subtotalLine = createEl(
      "span",
      "item-subtotal",
      `Monthly contribution: ${formatUsd(getItemMonthlyUsd(item))}`
    );
    details.append(unitLine, qtyLine, subtotalLine);

    const actions = createEl("div", "item-actions");

    const incBtn = createEl("button", undefined, `+ ${item.name}`);
    incBtn.type = "button";
    incBtn.addEventListener("click", () => {
      item.qty += 1;
      render();
    });

    const decBtn = createEl("button", undefined, `- ${item.name}`);
    decBtn.type = "button";
    decBtn.addEventListener("click", () => {
      item.qty = Math.max(1, item.qty - 1);
      render();
    });

    const toggleBtn = createEl("button", undefined, `Toggle ${item.name}`);
    toggleBtn.type = "button";
    toggleBtn.addEventListener("click", () => {
      item.active = !item.active;
      render();
    });

    actions.append(incBtn, decBtn, toggleBtn);
    card.append(header, details, actions);
    return card;
  }

  function render(): void {
    const root = document.getElementById("app");
    if (!root) {
      return;
    }

    const visibleItems = getVisibleItems();
    const activeVisibleCount = visibleItems.filter((item) => item.active).length;
    const monthlyUsd = visibleItems.reduce(
      (sum, item) => sum + getItemMonthlyUsd(item),
      0
    );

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
    header.append(titleWrap);

    const controlsBar = createEl("section", "controls-bar");
    const filterGroup = createEl("div", "filter-group");
    filterGroup.setAttribute("role", "group");
    filterGroup.setAttribute("aria-label", "Category filter");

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
        render();
      });
      filterGroup.appendChild(btn);
    }
    controlsBar.appendChild(filterGroup);

    const metricsSection = createEl("section", "metrics-grid");
    metricsSection.append(
      createMetricCard(
        "Active Items",
        `${activeVisibleCount} / ${visibleItems.length}`
      ),
      createMetricCard("Monthly USD", formatUsd(monthlyUsd))
    );

    const chartPanel = createEl("section", "chart-panel");
    chartPanel.append(
      createEl("h2", "section-title", "Quote Breakdown"),
      renderChart(visibleItems)
    );

    const itemsSection = createEl("section");
    itemsSection.appendChild(createEl("h2", "section-title", "Line Items"));
    const itemsGrid = createEl("div", "items-grid");
    for (const item of visibleItems) {
      itemsGrid.appendChild(renderItemCard(item));
    }
    itemsSection.appendChild(itemsGrid);

    container.append(
      header,
      controlsBar,
      metricsSection,
      chartPanel,
      itemsSection
    );

    root.replaceChildren(container);
  }

  render();
})();
