# B experiments — reproducible evidence

## B 0.37 blind 100-task first-try benchmark (Study E, pre-registered)

[One hundred blind first-try tasks](../experiments/first-try-100/README.md) across four 25-task domains (`A01–A25` standalone Go `bvm` logic/enums/records/summarize/contracts, `B01–B25` physical units & exact decimal `Money[...]`, `C01–C25` interactive Web UI/WCAG/SVG in headless Chromium, `D01–D25` cross-ecosystem libraries & pure-B compatibility adapters), written as pure Attempt #1 with zero compiler runs under a `1,990`-token unified guide (`docs/B_UNIFIED_GUIDE.md`, ≤ 2,000 cap). On the initial `0.37.0-rc1` check B scored **98/100 (98.0%)** compile & behavior, exposing two Python-vs-Go-`bvm` compiler parity bugs (`to_int(Text)` in `source_types.go`, `with { field = expr }` in `syntax.lark`); after fixing those two compiler parity bugs without modifying any submission, B `0.37.0` scored **100/100 (100.0%)** first-try compile OK and **100/100 (100.0%)** first-try behavior OK. On the matched 15-task CLI slice, B achieved **15/15 (0 errors)** in **918** `o200k_base` tokens vs Typed Python **15/15 (2,069 tokens, 2.25×)**, Go **14/15 (2,072 tokens, 2.26×)**, TypeScript **14/15 (2,861 tokens, 3.12×)**, and Rust **14/15 (2,920 tokens, 3.18×)**. On the matched 5-task Chromium Web slice, B achieved **5/5 (0 errors)** in **1,122** tokens vs TypeScript + HTML + CSS **5/5 (6,546 tokens, 5.83×)**.

## B 0.37 immortal backward compatibility & breaking library survival

[Automated eternal-compatibility suite](../experiments/immortal-compat/README.md) verifying `b seal`, `b upgrade`, and `[adapters]`: **35/35** frozen historical B editions (`0.1`–`0.33`, `0.20.1`, `0.33-claude`) sealed and executed offline via standalone Go `bvm`; **10/10** sealed capsules and native executables survived deletion of their v1 library; **10/10** breaking v2 library mutations (rename, swapped/added params, unit scale drift, VAT policy change, record field rename, rounding change, `Option[T]` return change, cross-edition `0.1` client -> `0.37` `enum`/`match` library) were rejected with zero downtime (working capsule & native executable preserved byte-for-byte); and **10/10** upgraded cleanly via checked pure-B compatibility adapters with **0 bytes edited** in the legacy client.

## B 0.37 universal library compatibility audit

[Static zero-execution library discovery audit](../experiments/library-coverage/README.md) verifying Python AST re-exports, `Sequence`/`Mapping`/`Literal`/`int | float`/`TypeAlias`/class methods, curated Python stdlib bindings, and automatic npm `.d.ts` discovery (`discover_dts`) across real installed packages (including `typescript.d.ts` and uncataloged npm/Python packages under `b check --strict`).

## B 0.36 interactive web lifecycle study (Study D, pre-registered)

[Three interactive web applications](../experiments/web-lifecycle-study/README.md) (`W1_currency_quote_studio`, `W2_incident_ops_board`, `W3_sprint_capacity_planner`) × 6 lifecycle stages (empty file + 5 edits) × 3 independent solvers per stack (108 graded stages in headless Chromium, 255 hidden DOM/interaction/SVG/a11y/WCAG checks per stack). B delivered **0 remaining errors** (255/255) vs TypeScript + HTML + CSS **1 remaining error** (254/255), used **205,319** total lifecycle `o200k_base` tokens (**46.8%** of TS+HTML+CSS's **438,451**) under a `1,908`-token guide cap, and had **0 raw HTML/CSS/JS strings**. Deterministic `replay.py` verifies all 18 Stage 5 snapshots with 0 mismatches.

## B 0.36 visual & interactive false friends (Study C, pre-registered)

[Thirty planted UI faults + six clean controls](../experiments/web-false-friends/README.md) across six categories (`low_contrast`, `mixed_layout_units`, `invalid_layout_bounds`, `non_exhaustive_ui_enum`, `broken_event_binding`, `accessibility_fault`). Measured purely via real static checkers before execution: B (`b check --strict`) stopped **30/30 (100.0%)** with **0/6** false positives vs strict TypeScript (`tsc --strict --noEmit --noImplicitReturns --noFallthroughCasesInSwitch`) + HTML + CSS **4/30 (13.3%)**.

## B 0.29 the long run, Python calibration (pre-registered)

[A build from an empty file and eight interacting changes](../experiments/longrun/PREREGISTRATION.md) to a subscription-invoicing program. Three typed-Python Haiku solvers delivered 0 wrong units in 1 908. The B stage was not run.

## B 0.29 cross-cutting changes, Python calibration (pre-registered)

[Three changes that reach several modules](../experiments/crosscut/PREREGISTRATION.md) of an inherited invoicing program. Three typed-Python Haiku solvers. Every amount was right. The only graded errors came from how one solver read a sentence. The B stage was not run.

## B 0.28 a silent library upgrade (pre-registered)

[A Python library starts returning VAT-inclusive prices](../experiments/upgrade/PREREGISTRATION.md) between two changes. Three Haiku solvers per language. No wrong quotes in either language: every solver noticed the upgrade during the next change. The hypothesis that B's library examples reduce wrong results failed.

## B 0.28 ambiguous changes (pre-registered)

[Three ambiguous owner changes](../experiments/ambiguity/PREREGISTRATION.md), three Haiku solvers per language. No wrong totals and no questions in either language. The hypothesis that `also` and `b ask` reduce wrong totals failed its kill criterion.

## B 0.24 units at a language border

[Seven unit mistakes](../experiments/border-units/README.md) in a program that uses two Python libraries in imperial units. B rejects six before running. Typed Python runs all seven with wrong results. The experiment also found a folding bug in B 0.22, which is fixed.

## B 0.20 decisions as source

[Hidden policies](../experiments/decisions/README.md) compare how many examples B needs when it chooses its own questions with the same number of random examples. Two requirement changes count the owner's lines and answers.

## B 0.19 precedent questions

[Seven booking programs](../experiments/precedent-questions/README.md) receive the same request to extend a rule. The study records when `b ask` settles the meaning from an existing case, which question it asks otherwise and whether each answer runs.

## B 0.18 executable changes

[Bookings and sensor readings](../experiments/executable-changes/README.md) exercise the same declaration as running code and as a constraint on a revision. The comparison measures mutations caught, state across two events, text tokens and local execution time. [A two-edit author trial](../experiments/executable-changes/first-use/README.md) records first submissions in B and Python.

## B 0.17 ordered histories

[Ordered counts](../experiments/ordered-history/README.md) compare consecutive late ticks and overlapping subtitle intervals against independent definitions. A [translation check](../experiments/ordered-history/loop-proof.md) confirms that the loop emitted for one Boolean pair counter has the same structure as an inductively justified reference.

## B 0.16 collection reductions

[Pulse timing study](../experiments/collection-reductions/README.md). One B expression computes five values from a stream of offsets supplied as a list. The experiment compares actual results with an independent oracle, splits the lists to test composition, and times public calls separately from the compiled loop. A [paired first-use task](../experiments/collection-reductions/first-use/README.md) records the parser rejection that led to allowing newlines after a declaration’s equals sign.

## B 0.15 compact edits and subtitle maintenance

The [encoding comparison](../experiments/shorthand-encoding/README.md) measures source spelling and recoverable equality instructions under two token vocabularies. The [shorthand editing pilot](../experiments/shorthand-pilot/README.md) measures whether models can generate those changes. A [subtitle maintenance study](../experiments/subtitle-maintenance/README.md) compares edits to B and typed Python rules in a shared WebVTT checker.

## B 0.14 executable handoffs

The [handoff pilot](../experiments/handoff-pilot/README.md) compares a pending conditional edit with a task-matched note and checks a stale instruction against the current product brief. The [token measurements](../experiments/handoff-cost/README.md) compare reading whole files, extracting a single note and excluding prose before building a prompt.

## B 0.13 editing registers

The [register pilot](../experiments/register-pilot/README.md) compares ordinary and table presentations of the same two starting programs. Four additional runs use the ordinary starters with the table syntax disabled. The [coordinate example](registers.md#where-a-rule-holds) checks when a familiar rule survives rounding to the nearest lower grid point.

## B 0.12 first-pass changes and library reuse

[Independent AI editing tasks](../experiments/first-pass/README.md) count submitted patches until behavior passes. [Two-call requirements](../experiments/joint-design/README.md) compare B with a shared parameter, a whole-layout oracle and typed Python. [Node interoperability](../experiments/node-interop/README.md) exercises actual package exports and boundary failures.

## B 0.11 contract questions

The [matched B/Python/plain-language experiment](../experiments/intent-pilot/README.md) scores later edits against an independent scripted owner. Separate comparisons examine [questions about one edit](../experiments/edit-questions/README.md), [exact and greedy interview depth](../experiments/intent-limits/README.md) and [requirements that relate outputs of different calls](../experiments/layout-coherence/README.md).

## B 0.10 contract discovery

[Two independently scored AI tasks](../experiments/contract-pilot/README.md) compare the same compiler with candidate discovery shown or hidden. The [booking example](contract-discovery.md) checks a conservation law across calls. Earlier small AI trials covered [billing revisions](../experiments/change-pilot/README.md) and [conditional guarantees](../experiments/law-pilot/README.md).

## B v0.3 implemented experiments

1. **Typed foreign Python imports:** real `statistics.median` and `json.dumps` can be used in strict mode after explicit `foreign` declarations without modifying the built-in registry. The checker validates argument types and arity, and runtime guards check returned values. Fake signatures are deliberately tested and can fail at runtime; the declared behavior remains an unproved assumption.
2. **Native B conditionals:** `if condition then a else b` parses into B's AST, performs static branch type checks, propagates statically known results and lowers into a Python conditional expression. Only the selected branch executes at runtime.
3. **Nested dynamic guards:** narrowing `List[Any]` to `List[Int]` now requires a runtime check of every element. A mixed literal and a dynamically imported JSON result are tested as negative cases.
4. **True multi-runtime text processing:** B calls `statistics.mean`, .NET's `Regex.IsMatch` and .NET's `Math.Sqrt` in a single program. The .NET host's actual execution is exercised in GitHub CI; when .NET is unavailable locally, its runtime tests are marked skipped, not passed.
5. **Boundary normalization discovered by CI:** .NET serializes the floating-point value `6.0` as JSON `6`. The initial bridge accepted the result as a `Float` but left a Python `int` in B. B now converts compatible numeric values to finite Python floats, recursively normalizes typed lists, and rejects an integer too large for `Float`. The actual .NET host test exposed this defect.
6. **Machine-readable diagnostics and explicit extension policy:** `b check FILE.bee --json` outputs accepted/rejected status, static diagnostics and foreign assumptions. `.b` and `.bsrc` remain compatible; `.bee` is the preferred source extension.
7. **Differential expression testing:** a reproducible seeded test generates 300 B arithmetic/conditional expressions and compares their results against equivalent Python expressions. This covers only the implemented expression subset, not general correctness.

## What these tests do not establish

- The small maintenance pilots have no independently maintained multi-project benchmark.
- No controlled comparison with Python, C# or other languages for model cost, token count, correctness rate or latency has yet been performed.
- Foreign declarations are assumed, not proven. The imported libraries can perform side effects and can have behavioral bugs.
- The compiler has not been formally verified. Native compiler lowering to Python is not equivalent to an ahead-of-time B executable.
- The current .NET JSON-lines bridge copies data and is not appropriate for high-throughput large-array exchange.

## Repeat

```sh
python -m pip install -e '.[dev]'
pytest -q
b check examples/auto_discovery.bee --strict --json
b run examples/polyglot.bee
b inspect py:b_examples.demo_lib
b inspect net:System.Math --verify
```

The final test requires .NET 10. CI installs the SDK and builds the host. To test model-directed programming, compare this B implementation with real Python/.NET baselines using the same model, tasks, attempts and compute budget. Include library availability, typing effort and FFI adapter creation in the full cost.


## B v0.3 incremental experiments

8. **Non-executing Python signature extraction:** `b_examples/demo_lib.pyi` is parsed using `ast.parse`, not imported. B uses its supported typed exports with no explicit `foreign` declarations. Tests assert that checking a source with an import-time side effect does not trigger the target module. Since 0.10 this also covers ordinary filesystem parent packages.
9. **Reject rather than invent signatures:** unknown typing constructs, overloads and nonrepresentable annotations are skipped. Strict checking then refuses the unknown call. Explicitly wrong argument types and positional argument counts fail before execution.
10. **Foreign contract honesty:** a stub that claims the wrong return type gets caught by a runtime guard, but a correct type with a wrong value would remain undetected. `b check --json` records metadata signatures as assumptions even in strict mode.
11. **.NET metadata drift gate:** a reflection endpoint lists transport-compatible overloads on the *already permitted* .NET types. `b inspect net:System.Math --verify` compares the host results with the manifest used for checking. This is a metadata consistency test, not general .NET reflection or proof.
12. **Source filename transition:** `.bee` is the preferred source form, while `.bsrc` and `.b` are accepted for compatibility. `.be` is intentionally rejected due to the existing Berry language.

These experiments do not yet benchmark any language model, the token budget or correctness against independent real-world tasks. Future benchmarks must account for the cost of acquiring metadata and building adapters rather than comparing only source length.

## B v0.4 experiments: polymorphism and boundaries

13. **Python overloads:** parse a pair of real `@overload` variants from `.pyi` as an `Overloads` value. `Int` and `Text` inputs select distinct runtime signatures; an `Any` input that could match both fails in B before execution (`E_OVERLOAD_AMBIGUOUS`). This is intentionally *not* the full Python overload-matching specification.
14. **Explicit absence:** `Option[T]` is distinct from `T`. A function returning `int | None` or `Optional[int]` produces `Option[Int]` in B; `let value: Int = possible` is rejected at check time.
15. **Typed dictionaries:** `Dict[Text,T]` and `{ "key": value }` literals are first-class B operations. Dictionary values and keys are recursively validated across typed boundaries. An intentionally dishonest stub returning `dict[str,int]` with string values is rejected at runtime.
16. **Earlier rejection:** incompatible concrete types in a literal list or dictionary now fail immediately, rather than turning into an accidental dynamic `Any` and failing after execution.
17. **Bounded trust:** the `.pyi` source is parsed, not imported as executable metadata. This does not validate the *semantic truth* of any stub or the target package's side effects.
18. **Historical extension checks:** `.bee` stays canonical, `.b4` is a supported, optional alias. `.bi` is already taken by FreeBASIC. Extension collision is not a property the compiler can solve.

Repeat B 0.4 experiments:

```sh
pytest -q
b inspect py:b_examples.poly_lib --json
b check examples/polytypes.bee --strict --json
b run examples/polytypes.bee
```

19. **Typed fallback with no duplicated effects:** `optional ?? fallback` requires `Option[T]`, rejects incompatible defaults, evaluates the optional-producing expression once and never evaluates the default unless needed. A stateful foreign function is used as the regression test.

As in earlier versions, these are language and interoperability tests, **not** measurements of independent AI-generated code quality, total cost per correct task, or general proof of imported library behavior.

## B 0.5 experimental results (2026-11-21)

- Checked BIR is now used as the Python backend's input. The language's earlier Python AST lowering path was replaced, while the existing test suite remains a regression oracle.
- Tests cover typed BIR export, distinct Python/.NET symbols, explicit null literal serialization, refusal of malformed IR operations, constant folding, foreign side-effect preservation, CLI reporting and conservative library coverage audit.
- Large-package audit on locally installed NumPy, pandas, SciPy, SymPy and Pydantic finds **very low static coverage**. This is expected for B's small type language; it is an exposed blocker, not evidence of universal support. Details and precise denominators in [library audit](library-audit.md).
- A dynamic NumPy call works in non-strict mode; the checker does **not** understand NumPy's API signature in strict mode.
- None of these tests measures AI code-generation performance or proves the compiler semantically correct on all B programs.

## B 0.6 – contracts and effect preflight (21 November 2026)

The experimental feature set is intentionally narrow. The local check reports the existing test suite and the new contracts/effects tests, including adversarial tests for foreign calls, variable-arity preconditions, inconsistent integer bounds and `Int -> Float` rounding. Two SDK-dependent integration tests are only run by GitHub CI.

`tests/test_contracts_differential.py` uses a fixed seed to construct 240 bounded integer contracts and compares `proved-interval` claims against enumerated actual executions. This regression check did **not** find a counterexample; it is neither a formal soundness proof nor a comparison of different AI models. See [the specification](contracts-effects.md).

The actual research hypothesis is unproven: whether B's native contracts/effects reduce end-to-end AI programming cost compared with mature existing tools at equal budgets. This must be tested independently later.

## B 0.7 – native adoption of foreign Python source (21 November 2026)

`b adopt-audit py:MODULE --json` measures functions **eligible to be recompiled as native B** under the tiny typed-expression subset (not all library functions and not all Python interop). Observed using local CPython 3.13: controlled `b_examples.pure_kernels` 5/9, standard library `statistics` 0/20, standard library `textwrap` 0/5. The failure on large real libraries is a meaningful limitation, not evidence that the language is universally compatible. The local regression suite includes 2,000 seeded result comparisons between admitted B functions and their Python-source counterparts, plus tests for rejection of calls, global state, decorated functions, invalid types, unsupported syntax, and modules with import-time side effects. These are empirical regression checks, not general semantic equivalence proofs.

Use `python -m scripts.benchmark_adoption` to rerun the observations and `b ir examples/adopt.bee --strict` to inspect inlined native BIR and source hashes. **Next gate:** measure adoption eligibility in real packages; make controlled ABI/interop comparisons; only expand accepted Python syntax when its semantics can be matched exactly for the B type domain. An independent AI implementation benchmark remains pending.
