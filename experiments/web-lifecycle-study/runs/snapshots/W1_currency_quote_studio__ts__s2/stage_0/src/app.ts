type Category = "Core" | "AddOn";
type CategoryFilter = "All" | Category;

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

const CATEGORIES: readonly CategoryFilter[] = ["All", "Core", "AddOn"];

const state: AppState = {
  items: INITIAL_ITEMS.map((item) => ({ ...item })),
  categoryFilter: "All",
};

function formatUsd(amount: number): string {
  return `$${amount.toFixed(2)}`;
}

function getVisibleItems(): QuoteItem[] {
  if (state.categoryFilter === "All") {
    return state.items;
  }
  return state.items.filter((item) => item.category === state.categoryFilter);
}

function getItemMonthlyUsd(item: QuoteItem): number {
  return item.active ? item.unitPriceUsd * item.qty : 0;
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

function renderBarChart(visibleItems: QuoteItem[]): SVGSVGElement {
  const width = 680;
  const height = 240;
  const padLeft = 56;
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

  const values = visibleItems.map((item) => getItemMonthlyUsd(item));
  const maxVal = Math.max(100, ...values);

  // Baseline axis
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

  // Y-axis max label
  const maxLabel = createSvgElement("text", {
    x: String(padLeft - 8),
    y: String(padTop + 4),
    "text-anchor": "end",
    "font-size": "11",
    fill: "var(--chart-label)",
  });
  maxLabel.textContent = formatUsd(maxVal);
  svg.appendChild(maxLabel);

  const zeroLabel = createSvgElement("text", {
    x: String(padLeft - 8),
    y: String(baselineY + 4),
    "text-anchor": "end",
    "font-size": "11",
    fill: "var(--chart-label)",
  });
  zeroLabel.textContent = "$0";
  svg.appendChild(zeroLabel);

  const count = Math.max(1, visibleItems.length);
  const slotWidth = plotWidth / count;
  const barWidth = Math.min(84, slotWidth * 0.56);

  visibleItems.forEach((item, index) => {
    const val = getItemMonthlyUsd(item);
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
    valText.textContent = formatUsd(val);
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
  render();
}

function toggleItemActive(id: string): void {
  const item = state.items.find((entry) => entry.id === id);
  if (!item) {
    return;
  }
  item.active = !item.active;
  render();
}

function setCategoryFilter(category: CategoryFilter): void {
  state.categoryFilter = category;
  render();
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
    `Unit Price: ${formatUsd(item.unitPriceUsd)} / mo`
  );
  const qtyLine = createElement("span", undefined, `Quantity: ${item.qty}`);
  const subtotal = createElement(
    "div",
    "item-subtotal",
    `Monthly Contribution: ${formatUsd(getItemMonthlyUsd(item))}`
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

function render(): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }

  const visibleItems = getVisibleItems();
  const activeVisibleCount = visibleItems.filter((item) => item.active).length;
  const monthlyUsdTotal = visibleItems.reduce(
    (sum, item) => sum + getItemMonthlyUsd(item),
    0
  );

  const shell = createElement("main", "studio-shell");

  // Header
  const header = createElement("header", "studio-header");
  const titleGroup = createElement("div");
  const h1 = createElement("h1", undefined, "SaaS Quote Studio");
  const subtitle = createElement(
    "p",
    "studio-subtitle",
    "Configure line items, quantities, and active status to build your monthly SaaS quote."
  );
  titleGroup.append(h1, subtitle);

  const filterBar = createElement("nav", "filter-bar");
  filterBar.setAttribute("aria-label", "Category Filter");
  for (const cat of CATEGORIES) {
    const btn = createElement("button", "btn", cat);
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(state.categoryFilter === cat));
    btn.addEventListener("click", () => setCategoryFilter(cat));
    filterBar.appendChild(btn);
  }
  header.append(titleGroup, filterBar);

  // Metrics
  const metricsSection = createElement("section", "metrics-grid");
  metricsSection.setAttribute("aria-label", "Quote Metrics");
  metricsSection.append(
    createMetricCard("Active Items", `${activeVisibleCount} / ${visibleItems.length}`),
    createMetricCard("Monthly USD", formatUsd(monthlyUsdTotal))
  );

  // Chart
  const chartPanel = createElement("section", "panel");
  chartPanel.appendChild(createElement("h2", "panel-title", "Quote Breakdown"));
  const chartContainer = createElement("div", "chart-container");
  chartContainer.appendChild(renderBarChart(visibleItems));
  chartPanel.appendChild(chartContainer);

  // Line items
  const itemsSection = createElement("section");
  itemsSection.setAttribute("aria-label", "Line Items");
  const itemsGrid = createElement("div", "items-grid");
  for (const item of visibleItems) {
    itemsGrid.appendChild(renderItemCard(item));
  }
  itemsSection.appendChild(itemsGrid);

  shell.append(header, metricsSection, chartPanel, itemsSection);
  root.replaceChildren(shell);
}

render();
