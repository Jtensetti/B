# Universal Library Compatibility Audit (B Tools 0.37.0)

Static zero-execution API discovery across real Python modules (direct functions, re-exports, class methods, `Sequence`/`Mapping`/`Literal`/`int | float`/optional kw-only defaults) and TypeScript `.d.ts` auto-discovery for arbitrary npm packages.

## Live Strict-Mode Zero-Boilerplate Verification

- Uncataloged npm package (`acme-math` with `.d.ts`, **0 `foreign` lines**) in `--strict`: **PASS**
- Python package re-export (`from ._core import score as compute_score`) + `Sequence[int | float]` + `Mapping[str, float]` + optional kw-only `Literal` default in `--strict`: **PASS**

## Python Modules Audited (Static, Zero Execution)

| Module | Direct Typed | Re-exports Typed | Class Methods Typed | Total Typed Callables |
|---|---:|---:|---:|---:|
| `b_examples.demo_lib` | 3 / 3 | 0 | 0 | **3** |
| `b_examples.poly_lib` | 4 / 4 | 0 | 0 | **4** |
| `packaging.utils` | 1 / 5 | 0 | 0 | **1** |
| `idna.core` | 7 / 14 | 1 | 0 | **8** |
| `anyio` | 0 / 0 | 3 | 0 | **3** |
| `pydantic` | 0 / 0 | 0 | 0 | **0** |
| `pytest` | 0 / 0 | 3 | 0 | **3** |
| `statistics` | 0 / 18 | 0 | 0 | **11** |
| `textwrap` | 0 / 5 | 0 | 0 | **5** |
| `urllib.parse` | 0 / 28 | 0 | 0 | **5** |
| `html` | 0 / 2 | 0 | 0 | **2** |
| `re` | 0 / 12 | 0 | 0 | **4** |
| `json` | 0 / 5 | 0 | 0 | **0** |

## Installed npm Packages Audited via `.d.ts` Auto-Discovery

| npm Package | `.d.ts` Found | Auto-Discovered Typed Functions | Sample Exports |
|---|---|---:|---|
| `typescript` | Yes | **12** | `couldStartTrivia`, `decodedTextSpanIntersectsWith`, `getShebang`, `getSupportedCodeFixes`, `isBuildCommand` |
