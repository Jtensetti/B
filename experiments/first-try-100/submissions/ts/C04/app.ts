(() => {
  type RegionName = "North" | "South";
  type RegionFilter = "All" | RegionName;

  interface RegionDatum {
    readonly region: RegionName;
    readonly revenue: number;
  }

  const SVG_NS = "http://www.w3.org/2000/svg";
  const MAX_REVENUE = 120;
  const CHART_WIDTH = 320;
  const BASELINE_Y = 160;
  const MAX_BAR_HEIGHT = 130;
  const BAR_WIDTH = 72;

  const DATA: readonly RegionDatum[] = [
    { region: "North", revenue: 120 },
    { region: "South", revenue: 80 },
  ];

  function requireElement<T extends Element>(selector: string): T {
    const element = document.querySelector<T>(selector);
    if (element === null) {
      throw new Error(`Missing required element: ${selector}`);
    }
    return element;
  }

  function parseRegionFilter(value: string): RegionFilter {
    if (value === "North" || value === "South") {
      return value;
    }
    return "All";
  }

  function createSvgText(x: number, y: number, content: string): SVGTextElement {
    const text = document.createElementNS(SVG_NS, "text");
    text.setAttribute("x", String(x));
    text.setAttribute("y", String(y));
    text.setAttribute("text-anchor", "middle");
    text.setAttribute("fill", "#0f172a");
    text.setAttribute("font-size", "13");
    text.setAttribute("font-weight", "600");
    text.textContent = content;
    return text;
  }

  function init(): void {
    const regionSelect = requireElement<HTMLSelectElement>("#region-select");
    const selectedValue = requireElement<HTMLSpanElement>("#selected-value");
    const chartSvg = requireElement<SVGSVGElement>('svg[aria-label="Revenue"]');

    const render = (): void => {
      const selected = parseRegionFilter(regionSelect.value);
      selectedValue.textContent = selected;

      const visible =
        selected === "All"
          ? DATA
          : DATA.filter((item) => item.region === selected);

      while (chartSvg.firstChild !== null) {
        chartSvg.removeChild(chartSvg.firstChild);
      }

      const slotWidth = CHART_WIDTH / visible.length;

      visible.forEach((item, index) => {
        const barHeight = Math.round((item.revenue / MAX_REVENUE) * MAX_BAR_HEIGHT);
        const centerX = Math.round(slotWidth * index + slotWidth / 2);
        const x = Math.round(centerX - BAR_WIDTH / 2);
        const y = BASELINE_Y - barHeight;

        const rect = document.createElementNS(SVG_NS, "rect");
        rect.setAttribute("x", String(x));
        rect.setAttribute("y", String(y));
        rect.setAttribute("width", String(BAR_WIDTH));
        rect.setAttribute("height", String(barHeight));
        rect.setAttribute("rx", "4");
        rect.setAttribute("fill", "#1d4ed8");
        rect.setAttribute("data-region", item.region);
        chartSvg.appendChild(rect);

        chartSvg.appendChild(createSvgText(centerX, y - 8, String(item.revenue)));
        chartSvg.appendChild(createSvgText(centerX, BASELINE_Y + 22, item.region));
      });
    };

    regionSelect.addEventListener("change", render);
    render();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
