(() => {
  const BUDGET_LIMIT = 1000;

  function requireElement<T extends Element>(selector: string): T {
    const element = document.querySelector<T>(selector);
    if (element === null) {
      throw new Error(`Missing required element: ${selector}`);
    }
    return element;
  }

  function init(): void {
    const spentInput = requireElement<HTMLInputElement>("#spent-input");
    const statusValue = requireElement<HTMLSpanElement>("#status-value");
    const usageProgress = requireElement<HTMLProgressElement>("#usage-progress");
    const usagePercent = requireElement<HTMLSpanElement>("#usage-percent");

    const render = (): void => {
      const parsed = Number(spentInput.value);
      const spent = Number.isFinite(parsed) ? parsed : 0;
      const isOver = spent > BUDGET_LIMIT;

      statusValue.textContent = isOver ? "Over" : "OK";
      statusValue.classList.toggle("is-over", isOver);

      const clamped = Math.max(0, Math.min(spent, BUDGET_LIMIT));
      const pct = Math.round((Math.max(0, spent) / BUDGET_LIMIT) * 100);
      usageProgress.max = BUDGET_LIMIT;
      usageProgress.value = clamped;
      usageProgress.textContent = `${pct}%`;
      usagePercent.textContent = `${pct}%`;
    };

    spentInput.addEventListener("input", render);
    spentInput.addEventListener("change", render);
    render();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
