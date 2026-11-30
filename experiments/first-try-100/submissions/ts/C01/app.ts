(() => {
  function requireElement<T extends Element>(selector: string): T {
    const element = document.querySelector<T>(selector);
    if (element === null) {
      throw new Error(`Missing required element: ${selector}`);
    }
    return element;
  }

  function init(): void {
    let count = 0;

    const countValue = requireElement<HTMLSpanElement>("#count-value");
    const incrementBtn = requireElement<HTMLButtonElement>("#increment-btn");
    const resetBtn = requireElement<HTMLButtonElement>("#reset-btn");

    const render = (): void => {
      countValue.textContent = String(count);
    };

    incrementBtn.addEventListener("click", () => {
      count += 1;
      render();
    });

    resetBtn.addEventListener("click", () => {
      count = 0;
      render();
    });

    render();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
