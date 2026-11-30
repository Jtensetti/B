(() => {
  function requireElement<T extends Element>(selector: string): T {
    const element = document.querySelector<T>(selector);
    if (element === null) {
      throw new Error(`Missing required element: ${selector}`);
    }
    return element;
  }

  function init(): void {
    const toggle = requireElement<HTMLInputElement>("#dark-mode-toggle");
    const themeValue = requireElement<HTMLSpanElement>("#theme-value");

    const render = (): void => {
      const isDark = toggle.checked;
      document.documentElement.setAttribute(
        "data-theme",
        isDark ? "dark" : "light"
      );
      themeValue.textContent = isDark ? "Dark" : "Light";
    };

    toggle.addEventListener("change", render);
    render();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
