# TypeScript + HTML + CSS Web App Guide

Build a clean, idiomatic, zero-dependency browser application split across three source files in your workspace:
- `index.html` — document shell containing `<div id="app"></div>` (do not inline `<style>` or `<script>`; the build script automatically bundles `styles.css` and compiled `app.ts` into `dist/index.html`).
- `styles.css` — clean, accessible CSS styling (must satisfy WCAG 2.1 AA contrast ≥ 4.5:1 for normal text on all buttons, badges, headings, and cards in both light and dark modes).
- `app.ts` — strict TypeScript (`tsc --strict --noImplicitReturns --noFallthroughCasesInSwitch --target ES2022 --lib ES2022,DOM`) managing state, derived calculations, event handlers, DOM rendering, and SVG charts. Write `app.ts` as a plain browser script (no top-level `export` or `import`, as it is compiled and inlined into `<script>`).

## Accessibility & DOM Contract
Follow standard accessible HTML so Playwright checks work identically across implementations:
- Buttons: `<button type="button">Exact Label</button>`.
- Text/number inputs, selects, and checkboxes: pair with `<label>` (or `aria-label="Exact Label"`).
- Metrics: `<div data-metric-label="Exact Label"><span>Exact Label</span><strong class="metric-value">VALUE</strong></div>`.
- Progress bars: `<div role="progressbar" aria-label="Exact Label" aria-valuenow="..." aria-valuemin="0" aria-valuemax="...">`.
- SVG bar charts: `<svg role="img" aria-label="Exact Label" ...>` with one `<rect data-bar-label="..." data-bar-value="...">` per visible item.
- Preserve input focus or update DOM cleanly so interactive typing and clicking never throw console or runtime errors.

Run `./submit` after editing your files to compile with `tsc --strict`, bundle into `dist/index.html`, and run the public headless Chromium checks.
