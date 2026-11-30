(() => {
  const CITIES: readonly string[] = [
    "Stockholm",
    "Oslo",
    "Copenhagen",
    "Helsinki",
  ];

  function requireElement<T extends Element>(selector: string): T {
    const element = document.querySelector<T>(selector);
    if (element === null) {
      throw new Error(`Missing required element: ${selector}`);
    }
    return element;
  }

  function init(): void {
    const searchInput = requireElement<HTMLInputElement>("#search-input");
    const matchesValue = requireElement<HTMLSpanElement>("#matches-value");
    const cityList = requireElement<HTMLUListElement>("#city-list");

    const render = (): void => {
      const query = searchInput.value.trim().toLowerCase();
      const filtered = CITIES.filter((city) =>
        city.toLowerCase().includes(query)
      );

      matchesValue.textContent = String(filtered.length);

      while (cityList.firstChild !== null) {
        cityList.removeChild(cityList.firstChild);
      }

      for (const city of filtered) {
        const item = document.createElement("li");
        item.textContent = city;
        cityList.appendChild(item);
      }
    };

    searchInput.addEventListener("input", render);
    render();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
