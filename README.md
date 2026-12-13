# Bee 🐝

**[Try the standalone Bee Preview compiler](experiments/toolchain/README.md).**
It rebuilds itself from Bee source, checks typed modules, emits Comb, Hive
and executable applications, and can freeze a project with its exact
compiler. The VM and archive driver still use Go. The hosted compiler
remains necessary for web applications and foreign packages.

On the [frozen 432-source inventory](experiments/toolchain/COVERAGE.md),
the Bee compiler reproduced the bytes of all 103 successful standalone
Preview builds. Both front ends declined the other 329 inputs.
[Other tested workflows](experiments/toolchain/cross-workflows.md)
built 117 of those separately. These measurements cover selected build
modes. They do not measure complete language or library compatibility.

The [execution report](experiments/toolchain/execution.md) distinguishes
existing expected outputs from new probes. The [BIR reader written in Bee](bootstrap/bir/README.md)
builds an index of calls, names, contracts and effects for agents inspecting a program.
With BIR tools linked, `bee bir impact bootstrap/compiler.bee expression`
lists the statements that could be affected by changing that implementation.
The [measurements](experiments/toolchain/index-cost.md) include cases where
the compact index costs more tokens than the original source.
[Focus and edit](bootstrap/bir/SOURCE.md) return the affected source lines
and let an agent propose a change tied to those exact file bytes.
A [Hive renewal policy](bootstrap/hive-policy/README.md) specifies how to
test a successor after the former delivery has been withdrawn.

**New source edition:** [Bee 0.38 uses .bee, Comb and Hive](docs/vocabulary-038.md). The reference below also documents the frozen 0.37 release.

**Web design:** [Bee Pollen](design/pollen/README.md) is Bee’s expressive design language, with typed colour roles and a runnable component gallery.

**Bee is an independent experimental programming language.** Its grammar, compiler and intermediate representation (BIR) define how programs behave. In B, an example can define a rule, `keeping` can protect one decision when another changes, and quantities retain their physical dimensions through calculations. Static checks and type inference are part of B's own semantics.

**Earlier source edition (0.37).** Pin the source rules with `edition = "0.37"` in the `[language]` section of `b.toml`. Historical releases have their own frozen readers. Unmarked code keeps the defaults of its original build or run command. [Source edition selection](docs/compatibility.md) Programs normally use `.bee`. The compiler also accepts `.b4`, `.bsrc` and `.b`. [Unified B 0.37 guide](docs/B_UNIFIED_GUIDE.md) · [Start with a complete program](docs/for-models.md) · [Language reference](docs/language.md) · [Research goals and evidence](docs/vision.md) · [Results for all six permanence conditions](experiments/permanence/GOAL.md).

## Execution and libraries

[Reconcile a payment journal](examples/payment-reconciliation/README.md) with
exact integer amounts and per-payment checks. The standalone engine can
summarize a typed JSON array in one pass from a pipe.

The standalone B compiler and engine is one executable (`bvm`, written in Go). `bvm build app.bee -o app` reads pure B source — including `enum` sum types with exhaustive `match`, multi-module `.bee` imports, exact decimal `Money[...]` arithmetic (`big.Rat`), contracts, units, and linked BIR v3 libraries — and produces a self-contained native executable, offline, with no Python, Node or Go at either end. `b seal app.bee -o app.bcapsule.json --native app` seals the program's edition, checked BIR, embedded libraries and consumer contracts into an offline-runnable immortal capsule; when an upstream library publishes a breaking v2 release, `b upgrade` refuses breaking upgrades without touching the working artifact and lets you attach a checked pure-B compatibility adapter (`[adapters]` in `b.toml` / `--adapter`) with **0 bytes edited** in the legacy client. [Downloads, editions, immortal capsules and adapters](docs/compatibility.md).

Use `b build app.bee --target bpack -o app.bpack` to archive a program with its supported Python and npm dependencies, then run it with `bvm run app.bpack`. Pure B can also be sealed directly with `bvm build`. [Sealed packages, platform requirements and storage](docs/bpack.md).

The complete tools provide the frozen reference readers and foreign-library hosts. For a project that relies on native Python packages such as NumPy, use the hosted installation in that Python environment. `b qualify` records representative dependency calls and checks them on subsequent builds. In the registered upgrade suite B detected 24/24 faults, including 18 that required isolated library calls. [Method and comparison with Rust and Go](experiments/library-upgrades/RESULTS.md).

In a separate blind pilot on twelve synthetic upgrades, the baseline checker correctly attributed 4/6 faults and accepted 5/6 controls. After disclosure, fixes increased those counts to 5/6 and 6/6 on the same inputs. The general 99% goal remains open. [Sealed predictions and pilot results](experiments/blind-library-upgrades/pilot/README.md) · [Large library workloads](experiments/large-library-workloads/README.md)

`b check --strict` rejects known static warnings. `b run` uses the Python-hosted BIR backend (and also executes sealed `.bcapsule.json` capsules directly). `b build --target js` generates standalone Node.js for a subset of B and compatible `js:` imports. `b build --target web` lowers pure B logic, sum types (`enum`/`match`), reactive state, styles, views and SVG charts directly via BIR into a standalone HTML + CSS + JS bundle. Unsupported operations produce a backend diagnostic. Foreign code and native builds run with the caller's permissions. Checking a local project can invoke its toolchain.

| Ecosystem | Import and coverage |
| --- | --- |
| Python | `py:` statically discovers direct functions, re-exports, `Sequence`/`Mapping`/`Literal`/`int \| float` annotations, class methods, plus curated stdlib bindings (`math`, `statistics`, `textwrap`, `html`, `urllib.parse`, `difflib`, `re`). `adopt py:` translates a subset of pure source functions to BIR. |
| Node/npm | `js:` calls supported synchronous exports using catalog metadata, **automatic `.d.ts` discovery** for installed npm packages, or explicit `foreign` declarations. |
| Go | `go:strings` uses catalog metadata. `go:"./geo"` or `go:"strings"` reads supported Go functions through the toolchain. |
| Rust | `rs:std.f64` uses the supported standard-library catalog. `rust:"./pricing"` reads supported public functions of a local crate. |
| .NET | `net:System.Math` uses a host catalog. `cs:"./pricing"` reads supported public static methods from a local C# project. |

Unit annotations check the values a program passes across a boundary. `Money[SEK]`, `Money[USD]`, `Money[EUR]` and declared currencies execute with **exact decimal arithmetic** across Python, standalone Go `bvm`, Node.js and Web (`0.1 SEK + 0.2 SEK == 0.3 SEK`, `19.99 USD * 3 == 59.97 USD`). A library's declared behavior can be exercised with `b check --library-examples`. `b lock` and `b check --lock` compare recorded signatures and supported behavioral probes. These checks cover the declared interface and the inputs exercised.

For pure Preview programs, `b build app.bee --edition 0.39-preview --target js-exact -o app.cjs` uses BigInt and lossless integer JSON tokens on Node 24. Run with `node app.cjs`. Foreign imports and web views are outside this target. The original `js` target retains its safe-integer limits. Compare either target with `python -m scripts.replay_preview_exports --target js-exact` or `--target js`.

## What the measurements show

[Queen’s Hive browser layout](experiments/browser-layout/README.md) ran
2.39× as fast as the previous Bee engine on four fixed documents on one
Apple Silicon runner. Median peak memory fell 31–59% with identical drawing
commands. The comparison covers the standalone layout process.

| Experiment | Result on its own protocol |
| --- | --- |
| 100-task blind first-try benchmark (Study E, B 0.37) | Pure Attempt #1 (zero compiler runs) under a `1,990`-token guide: **98/100 (98.0%)** on `0.37.0-rc1` → **100/100 (100.0%)** compile & behavior on `0.37.0` after fixing 2 Python-vs-Go-`bvm` compiler parity bugs on the untouched submissions. Matched 15 CLI tasks: B **15/15 (0 errors, 918 tokens)** vs Python **15/15 (2,069, 2.25×)**, Go **14/15 (2,072, 2.26×)**, TypeScript **14/15 (2,861, 3.12×)**, Rust **14/15 (2,920, 3.18×)**. Matched 5 Chromium Web tasks: B **5/5 (1,122 tokens)** vs TS+HTML+CSS **5/5 (6,546, 5.83×)**. [Study E & preregistration](experiments/first-try-100/README.md) |
| Immortal backward compatibility & breaking v2 survival (B 0.37) | **36/36** frozen editions (including `0.20.1`, `0.33-claude` and `0.37`) sealed & executed offline via Go `bvm`; **10/10** survived v1 deletion; **10/10** breaking v2 library mutations rejected with zero downtime; **10/10** upgraded via checked pure-B adapters with **0 bytes edited** in the legacy client. [Immortal compatibility benchmark](experiments/immortal-compat/README.md) |
| Saved program changes across three tasks, B 0.20.1 | B used 11,402 added-source tokens. TypeScript came second at 13,095. All six languages had zero remaining errors in 540 hidden checks each. [Study and replay](experiments/sibling-study/README.md) |
| Model output across registered delivery and payroll tasks | B delivered zero wrong outputs in both. It used the most output tokens on delivery and the fewest on payroll. The registered third task does not yet have a complete comparable collection. [A/B totals](experiments/sibling/task-b/PREREGISTRATION.md) · [Third-task collection](experiments/sibling/task-c/COLLECTION.md) |
| Seeded boundary faults | With locks and probes B detected 25/25 planted faults and accepted all five clean controls. In a separate test of upstream changes on submitted programs, B 0.32's standard check detected 6/24. [Lock study](experiments/false-friends/README.md) · [Upstream change results](experiments/sibling/border/RESULTS.md) |
| Seeded visual & UI false friends (Study C) | Across 30 planted UI faults (WCAG 2.1 AA contrast, mixed layout units `px`/`rem`/`%`, negative bounds, non-exhaustive UI `enum`, broken event types, missing accessibility names) + 6 clean controls, B stopped **30/30 (100.0%)** with **0/6** false positives vs strict TypeScript + HTML + CSS **4/30 (13.3%)**. [Study C benchmark](experiments/web-false-friends/README.md) |
| Interactive web apps across 6 lifecycle stages (Study D) | Across 3 interactive web apps × 6 stages × 3 independent solvers per stack (108 graded stages in headless Chromium, 255 hidden DOM/interaction/SVG/a11y/WCAG checks per stack), B delivered **0 remaining errors** (TS+HTML+CSS: **1**) and used **205,319** total lifecycle `o200k_base` tokens (**46.8%** of TS+HTML+CSS's **438,451**) under a `1,908`-token guide cap and zero raw HTML/CSS/JS strings. [Study D & replay](experiments/web-lifecycle-study/README.md) |

These experiments cover particular tasks, libraries, compiler versions and comparison languages. Overall model cost, execution speed, fault detection and library coverage remain open research goals.

## Visual, interactive web apps with static guarantees (0.36–0.37)

B compiles multi-module `.bee` programs — combining `enum` sum types with exhaustive `match`, typed units/exact decimal currencies, `know` knowledge/decisions, reactive `state`/`action`, typed `style` blocks, declarative `view` trees and SVG charts — directly through BIR into a standalone web application (`b build --target web`), with zero raw inline HTML, CSS or JS strings:

```sh
b build examples/web/nordic_cloud_studio/app.bee --strict --target web -o examples/web/nordic_cloud_studio/dist/index.html
```

Before emitting a single byte of HTML/CSS/JS, B statically verifies:
- **WCAG 2.1 AA contrast (`E_CONTRAST`)** across typed `hex(...)` / `rgb(...)` colors, including branch-correlated Light/Dark theme containers.
- **Typed layout units (`E_LAYOUT_UNIT`, `E_LAYOUT_BOUNDS`)** so `px`, `rem`, `pct`, `vh`, `vw`, `ms` and `deg` never silently mix and negative padding/widths/radii are rejected at compile time.
- **Exhaustive UI states (`E_EXHAUSTIVE`)** over `enum` values in `match` expressions.
- **Accessibility & event safety (`E_A11Y`, `E_EVENT_TYPE`)** requiring accessible names on icon buttons/inputs/SVGs and statically checking `on_click` / `on_input` / `on_change` / `on_toggle` action signatures.

See the multi-module showcase in [`examples/web/nordic_cloud_studio/`](examples/web/nordic_cloud_studio/app.bee) (`model.bee`, `theme.bee`, `app.bee`).

## Write decisions; B writes the rule and asks what is missing

```bee
domain day: "mon", "tue", "wed", "thu", "fri", "sat", "sun"

fn price(child: Bool, day: Text) -> Int pure by examples
example price(false, "mon") == 100
example price(true, "sat") == 0

fn total(child: Bool, day: Text) -> Int pure = price(child, day) + 10
```

`price` has no body. B finds the simplest rules that fit the examples. `if child then 0 else 100` and `if day == "mon" then 100 else 0` both do, so `b ask` asks `price(false, "sat"): 100 or 0?` and shows what each answer makes of the function. `--answer 100 --apply` appends the example. Later it asks about Friday and Sunday, because only one example supports the Saturday case. After five answers the rule is `if child and day == "sat" then 0 else 100`.

A requirement change is one line. B asked about Sunday, so the change must name the earlier answer: `example price(true, "sun") == 0 was 100`. B asks once more, whether adults ride free on Sundays, and derives a rule covering both weekend days. Every example is checked on every compile, including examples of ordinary functions such as `total`. A changed result must state its previous value (`... == 120 was 100`), so an edit based on stale context fails. In the [decision experiment](experiments/decisions/README.md), B's own questions identify four of six hidden policies exactly, with 7–13 answers. Random examples need 1.4–2.9 times as many. B gets one policy wrong and refuses one that is not a rule over literals. [Syntax, search and limits](docs/examples.md).

## Decisions about the libraries you borrow

```bee
use py:b_examples.aviation as aviation
foreign aviation.fuel_burn(Duration[h]) -> Volume[gal]
example aviation.fuel_burn(2 h) == 19 gal within 0.001 gal
```

An example of an imported function states the behavior a program relies on. B checks its types and units while compiling. It checks the behavior when the program reaches the example, and `b check --library-examples` runs every such fact on its own after an upgrade. A library that changes its VAT rate is reported as `changed`, with the value it now returns. [Decisions about libraries](docs/library-examples.md).

## Bee knows what a week is

```bee
know kalender

fn pris(barn: Bool, dag: Text) -> Int pure by examples
example pris(false, "måndag") == 100
example pris(true, "lördag") == 0
```

`know kalender` brings in the weekdays, months and the groups `helg` and `vardag`, all written in B. A known group counts as one test when B derives a rule. Once the Saturday rule is settled, the change `example pris(true, "söndag") == 0 was 100` needs no further question: B derives `if barn and dag in helg then 0 else 100`. [What B knows and the limits](docs/knowledge.md).

## Units that never change, money that never mixes

```bee
fn speed(distance: Length, time: Duration) -> Speed pure = distance / time

print speed(1 mil, 45 min) as km per h
print (20 degC + 5 dK) as degF
print 10 USD * (10.5 SEK per USD) as kr
```

Output in order: `13.333333333333332`, `77.0`, `105.0`.

Units also cross language borders. `foreign aviation.takeoff_distance(Speed[knot], Mass[lb]) -> Length[ft]` lets a Python library keep working in knots, pounds and feet, while B converts at every call and rejects a mass passed as a speed. Units B lacks are borrowed from pint when it is installed. B knows about 130 units and their exact relations, including mil, hg and dl. `5 km + 2 kg`, `100 SEK + 5 USD` and `20 degC + 20 degC` are compile errors. Every currency is its own dimension, so money only changes currency through a rate the program states. `1 month` is refused because a month has no fixed length. The units are erased after checking, and values known at compile time are computed exactly. [Units and their limits](docs/units.md) · `know calendar`, `know physics` and `know currencies` add leap years, month lengths, exact SI constants and currency names, all written in B and checked by their own examples.

## Ask about the one booking a change leaves open

A child's ticket costs 100 and the booking fee is 10. Children already ride free on Saturdays. The request *"children ride free on Sundays"* can mean a Sunday total of 0 or 10. B uses the Saturday case as context and finds where the two readings part:

```sh
b ask examples/ask/booking.bee --with examples/ask/sunday.bee
```

```text
  nearest existing case: free_entry(true, "sat")
  fee: 10 here, 0 in the existing case
  question: total(true, "sun"): 10 or 0?
    10 (as declared): also free_entry(true, "sun") keeping seats, recipient, fee
    0 (like free_entry(true, "sat")): also free_entry(true, "sun") like (true, "sat") keeping seats, recipient
        and in fee: child and day == "sat" -> free_entry(child, day)
```

`--answer 0 --apply` writes the second program. The fee waiver had copied the Saturday condition, so B replaces it with a call to the rule after checking that nothing else changes. From then on every compilation checks the `like` clause: a Sunday child must be indistinguishable from a Saturday child. When the Saturday case already settles the meaning, B asks nothing. [Semantics and limits](docs/precedent-questions.md) · [Seven-program fixture study](experiments/precedent-questions/README.md).

## Extend a rule and protect the rest of a booking

```bee
also free_entry(true, "sun") keeping seats, recipient
```

This extends the existing ticket rule to children on Sundays. The ticket price follows the changed rule. The compiler rejects the declaration if seat accounting or receipt routing depends on that rule, including through another function.

```sh
b run examples/also/booking.bee
b run examples/also/booking.bee --with examples/also/sunday.bee
```

The price drops from 100 to 0. Both runs leave seven seats and send the receipt to the buyer. A separate check accepts an independently edited module when it can establish that it implements the same change to the accepted version. [Executable changes and the comparison boundary](docs/executable-changes.md) · [Measured comparison with a Python implementation](experiments/executable-changes/README.md).

## Count events that depend on history

```bee
fn late_pairs(offsets: List[Int]) -> Int pure ensures result >= 0 =
    count adjacent past, now in offsets where past > 0 and now > 0

print late_pairs([7, 4, 3, 0, 9])
```

This prints `2`. Three consecutive late ticks form two adjacent pairs. The compiler remembers one Boolean between ticks. Writing `count earlier` makes every earlier position eligible as a witness. Each current position contributes at most one. For example, to count overlapping subtitle cues with ordered starts, B can compare the current start with the largest preceding end time. The [subtitle example](experiments/ordered-history/patterns.bee) also accepts unsorted data and returns `none` for missing endpoints or nonpositive durations through its `overlap_count` entry point. [Language semantics](docs/language.md#ordered-counts) · [Results and limits](experiments/ordered-history/README.md).

## Compute several results in one traversal

```bee
fn audit(ms: List[Int], floor: Int) -> Dict[Text,Int] pure = summarize t in ms {
    cues: count
    short: count where t < floor
    missing_ms: sum (floor - t) where t < floor
}
let report = audit([1000, 480, 550], 550)
print report["missing_ms"] ?? 0
```

This prints `70`. B compiles the three fields into one loop. The function chooses which measurements matter. The compiler supplies the counters, initial values, and iteration order. A [runnable subtitle-duration audit](examples/cue-duration-audit.bee) reads a JSON array on standard input. The [collection experiment](experiments/collection-reductions/README.md) compares a five-field report with Python built-ins and a hand-written loop, including the cost of validation at the function boundary.

## Apply a small change from a compact row

```sh
cp examples/registers/dispatch.bee dispatch-work.bee
printf 'route 5 "express"\n' | b next dispatch-work.bee --from-short -
printf 'route 5 "express"\n' | b next dispatch-work.bee --from-short - --apply
```

The first command after copying displays `next route when days == 5 => "express"`. The second applies it. B recovers `days` because the target has exactly one parameter. For a function with several parameters the row includes the chosen name. Use an ordinary `next` condition for an interval or a combination of parameters. [Syntax and limits](docs/handoffs.md#compact-input) · [Comparison with ordinary B](experiments/shorthand-pilot/README.md).

## Leave the next edit in the program

```bee
fn route(days: Int) -> Text pure = if days < 3 then "priority" else "standard"
next route when days == 5 => "express"
```

This program still returns `"standard"` for day 5. `b next FILE` prints the pending instruction. Add `--context` to see the target function alongside it. `b next FILE --apply` checks it, adds the exception to the function and removes the instruction. The next run returns `"express"`. Both forms are B code with the usual types, contracts and effects. [Handoffs and upgrading old source](docs/handoffs.md).

## Edit a decision as a table

```bee
fn route(days: Int) -> Text pure = cases days {
    < 0 => "overdue"
    == 0 => "today"
    <= 3 => "priority"
    else => "standard"
}
```

`b view examples/registers/dispatch.bee --function route --register ordinary` displays the same function as nested `if` expressions. B checks that the full program has identical typed BIR before emitting the declaration. You can mix tables and formulas in one function. [Syntax, examples and limits](docs/registers.md) · [AI editing pilot](experiments/register-pilot/README.md).

## Use an existing npm function

```bee
use js:semver as versions
let chosen: Option[Text] = versions.maxSatisfying(["0.2.9", "0.2.10", "0.3.0"], "^0.2.0")
print chosen ?? "no compatible release"
```

B knows the signature of this semver 7 function. With Node and the package installed it prints `0.2.10`. Other packages can expose synchronous named exports through a typed declaration. The [examples](experiments/node-interop/README.md) include release selection, spelling suggestions and a program that passes values through three runtimes.

```sh
npm ci --prefix experiments/node-interop --ignore-scripts --no-audit --no-fund
b run experiments/node-interop/release.bee
b run experiments/node-interop/spelling.bee
```

## Catch a bad interaction in one check

`b check examples/intent/compact.bee --joint examples/intent/uniform.json` shows two individually legal rows that cannot share a screen under a uniform style. One command can check several relationships and give a concrete failing pair for each. In two maintenance tasks all eight AI submissions passed the independent oracle on the first try, four with B feedback and four with typed Python property feedback. [Joint checks](docs/joint-checks.md) · [Independent AI editing pilot](experiments/first-pass/README.md).

## Ask which requirement matters to an edit

A layout function returns gap 1 at rank 0. A proposed change returns 2 there. Several product requirements fit the original program. B can ask whether that one alternative is permitted, then decide the change on a finite input grid while leaving unrelated requirements open.

```sh
b clarify examples/intent/layout.bee examples/intent/layout.json --edit examples/intent/compact.bee
b clarify examples/intent/layout.bee examples/intent/layout.json --edit examples/intent/compact.bee \
  --answer '{"inputs":{"rank":0},"result":2,"allowed":true}' --json
```

In a matched two-product experiment, B, typed Python and fixed plain-language questions reached the same 48 correct edit decisions when the owner's rule was listed. Each active approach made eight mistakes across twelve decisions when the true rule was missing. [Command and limits](docs/contract-questions.md) · [Methods and results](experiments/intent-pilot/README.md).

## Ask B what a function does

`b discover` uses a finite set of candidate contracts and chooses inputs that separate competing rules. A second analysis can prove a surviving integer equality symbolically. Supply an independent expectation to check it against the same code.

```sh
b discover examples/conservation.bee --function accounted --expect 'result == free + booked' --json
b check examples/conservation-modular.bee --strict --require-proofs
```

The first command finds that a reservation preserves the total, checks the two helper bodies and reports both dependencies. The second checks a version whose helpers publish their exact changes. Callers can then rely on the declared conservation law.

In an eight-run AI pilot, all four solvers with discovery and all four without it met the same product requirements. Discovery added a compiler call per run. On one starter, copying a proved formula into the interface would exclude 34 of 41 allowed alternatives. [Command and proof limits](docs/contract-discovery.md) · [Tasks, submissions and independent scoring](experiments/contract-pilot/README.md).

## When a result depends on the input

In B 0.9 a producer can publish a checked rule such as “after tick three, velocity is negative.” A caller in that time range can prove that descent speed is positive. A second caller can safely use it as a divisor. A variant in which the body rebounds at tick five loses all three proofs.

```sh
b check examples/mechanics/flight.bee --strict --require-proofs
b impact examples/mechanics/flight.bee examples/mechanics/rebound.bee
```

On a sequencer maintenance task, six AI submissions passed all 102 behavior checks. The initial difference in checker calls disappeared when a new group learned its configuration upfront. See [conditional guarantees, examples and limits](docs/conditional-guarantees.md), the [AI maintenance experiment](experiments/law-pilot/README.md) and the [cross-language operator probe](experiments/operator-correspondence/README.md).

## What happens when a contract changes?

A provider used to promise a positive count. Its new contract permits zero. B 0.8 can follow that change into two callers. Adding a reserve of ten still produces at least ten. Dividing a cost by the count loses its guarantee that the denominator is nonzero.

```sh
b impact examples/revisions/count-positive.bee examples/revisions/count-zero.bee
b check examples/revisions/count-positive.bee --strict --require-proofs --json
b check examples/revisions/count-zero.bee --require-proofs --json  # exits 1
```

The report identifies the function, expression site, requirement, proof status and direct dependencies. Native B functions can use independently established integer contracts across calls. The analysis distinguishes a lost guarantee from a demonstrated runtime failure. See [contract analysis and revision comparison](docs/composition.md).

In a [single-task AI maintenance pilot](experiments/change-pilot/README.md), B 0.7, B 0.8 and typed Python each passed the same 110 behavior checks. A separate partial edit passed all four public examples while breaking two callers. B 0.8 identified both lost proofs. Total token and inference costs were unmeasured.

## Checked Python source adoption (0.7)

B can now compile a **small, explicitly restricted subset of Python source into native B functions**, rather than importing an entire Python module at runtime:

```bee
permit [console]
adopt py:b_examples.pure_kernels.square as sq
fn triple_square(x: Float) -> Float pure = sq(x) * 3.0
print triple_square(4.0)
```

The `adopt` directive reads a top-level Python function, translates allowed expression-only code into BIR, type-checks and emits a native B function. **The original Python module is not imported or executed** by that compiled function. Unsupported Python code is rejected (`E_ADOPT`), not silently interpreted. BIR records the source file SHA-256. Inspect candidates with `b adopt-audit py:MODULE --json`.

**Measured limitation:** the first narrow experiment adopted 5/9 functions in our controlled example but **0/20** in Python's real `statistics` module and **0/5** in `textwrap`. This is *not* general library integration or mathematical verification. See [the scope, results and limitations](docs/source-adoption.md).

## Contracts and effects (introduced in B 0.6)

**Effect budgets and function contracts are native B syntax**, checked before the Python backend executes. B can now prove a narrow family of integer postconditions, reject certain broken preconditions and effects, and enforce other contracts at runtime:

```bee
permit [console]
fn successor(x: Int) -> Int pure requires x >= 0 ensures result > 0 = x + 1
print successor(41)
```

`pure` forbids unknown foreign effects inside a B function. `permit [...]` tracks a small set of program effects (`console` and `foreign`), **not actual OS capabilities**. BIR records whether a postcondition is proved using integer intervals or only checked at runtime. An imported function's type does not prove its behavior. See [the contract and effect specification](docs/contracts-effects.md).

## BIR pipeline

The B parser and checker produce BIR v2, which records operations, contracts, effects and the assumed signatures of foreign calls. The standalone engine executes pure BIR directly, including linked B libraries in BIR v3. `b ir FILE` prints it as JSON. The Python backend handles all supported library adapters. The JavaScript backend handles its supported operations and direct npm imports.

BIR optimization folds supported pure literals without evaluating foreign functions or removing runtime type guards.

## A B program

```text
use py:statistics as stats
use net:System.Math as Math

fn square(x: Float) -> Float = x * x
let values = [3.0, 4.0, 5.0]
let avg: Float = stats.mean(values)
let result: Float = Math.Sqrt(square(avg) + 9.0)
print result
```

This is B source, not a Python program. The `statistics.mean` function runs in CPython and `System.Math.Sqrt` through the explicit .NET host. Both calls appear in the **same** BIR vocabulary with distinct foreign backend tags.

## Install and run

Installing the hosted tools from source requires Python 3.11+. The .NET example requires the .NET 10 SDK. The JavaScript examples use Node.js (CI uses Node 22) and any packages imported by the program.

```sh
python -m pip install -e '.[dev]'
b check examples/adopt.bee --strict
b run examples/adopt.bee
b adopt-audit py:statistics --json
b check examples/contracts.bee --strict --json
b run examples/contracts.bee
b check examples/effects.bee --strict
b run examples/effects.bee
b check examples/polyglot.bee --strict
b run examples/polyglot.bee
b ir examples/polyglot.bee --strict           # checked BIR as JSON
b ir examples/polyglot.bee --optimized        # BIR after pure literal folding
b build examples/polyglot.bee                 # show emitted Python backend code
b inspect py:b_examples.poly_lib --json      # static signatures
b audit py:b_examples.demo_lib --json        # coverage: direct functions only
pytest -q
```

To measure coverage of installed real packages (no installation is performed):

```sh
python -m scripts.audit_libraries > audit.json
b audit py:numpy --json
b run examples/numpy_unchecked.bee  # requires NumPy; dynamic, not strict-safe
```

## The important negative result

Our local audit on **21 November 2026** found that B 0.5 could statically understand **0 of 1 directly declared functions** in NumPy's root stub, which also contains hundreds of named re-exports. In the submodule `numpy._core.fromnumeric`, B could parse **0 of 41** direct public function declarations. This **does not mean NumPy has one function, or that zero NumPy functions can be executed by B**: it means our intentionally restricted signature reader cannot yet interpret its complex API definitions. See [the measured audit](docs/library-audit.md), [raw observation](docs/coverage-observed-2026-11-21.json) and [coverage tool](b_lang/audit.py).

This limitation matters more than adding new punctuation or another file extension. Next steps must tackle public re-exports, object/array types, generics, keyword arguments and verified conversions.

## Implemented boundaries

| Layer | Working today | Not yet provided |
| --- | --- | --- |
| B language | Own grammar, immutable names, typed functions (with optional return inference), sum types (`enum`) with exhaustive `match`, multi-module `.bee` imports (`import "./mod.bee" as m`), nominal & structural records (`record { ... }`, `with`), dimensioned `unit`/`currency` types (`as`, `to`, `scalar`), declarative reactive web UI (`style`, `state`, `action`, `view`, SVG charts), conditions, ordered decision tables, heterogeneous `summarize` with `.field` access, ordered counts, list comprehensions, `|>`, `??`, `pure`, `requires`, `ensures`, `permit`, `adopt`, `probe`, `expect` | General loops, user generics |
| BIR | Portable v1/v2 programs, v3 linked modules, checked signatures, effects and contracts. Standalone Go engine (`bvm`), hosted Python, Node.js (`--target js`), and standalone web (`--target web` HTML+CSS+JS) backends | Independent proof of wire-level types, source maps, native machine-code generation |
| Sibling interop | Direct live bridges for **Python (`py:`)**, **.NET (`net:`)**, **Node/npm (`js:`)**, **Go (`go:`)**, and **Rust (`rs:`, `rust:`)**, and local C# projects (`cs:`). [Bee Preview awaits native Node Promises](docs/interop.md#nodejs-and-npm-b-012). Behavioral dependency locks and consumer examples (`b lock`, `b qualify`) | Full typeshed / unrestricted external package discovery, general async interoperability and object handles |
| Correctness | Static types/units/currencies/false-friend checks, visual UI guards (WCAG 2.1 AA contrast, typed layout units, bounds, a11y, event types, exhaustive `match`), integer bounds, conditional guarantees, affine equalities, revision comparison, runtime contracts, behavioral drift locking, and conservative effect classification | General proof system, fine-grained external effects, sandboxing |
| Measured studies | Preregistered [Study A (false friends)](experiments/false-friends/README.md) (`25/25 = 100%` vs max sibling `5/25`), [Study B (54-run 6-language lifecycle)](experiments/sibling-study/README.md) (`0/540` errors; lowest `o200k_base` tokens), [Study C (visual UI false friends)](experiments/web-false-friends/README.md) (`30/30 = 100%`, `0/6` FP vs TS+HTML+CSS `4/30`), and [Study D (18-run web lifecycle)](experiments/web-lifecycle-study/README.md) (`0` vs `1` errors in Chromium; `205,319` vs `438,451` tokens) | Human developer studies, cross-model ensembles, multi-file systems codebases |

## Project references

- [Study D: Interactive web lifecycle study (0.36)](experiments/web-lifecycle-study/README.md)
- [Study C: Visual & UI false friends stopped before execution (0.36)](experiments/web-false-friends/README.md)
- [Nordic Cloud & Carbon Studio showcase app (0.36)](examples/web/nordic_cloud_studio/app.bee)
- [Study B: 6-language multi-ecosystem lifecycle study (0.20)](experiments/sibling-study/README.md)
- [Study A: False friends stopped before execution (0.19–0.20)](experiments/false-friends/README.md)
- [Contract questions about proposed edits (0.11)](docs/contract-questions.md)
- [Discovering and checking contracts (0.10)](docs/contract-discovery.md)
- [Contract analysis and revision comparison (0.8)](docs/composition.md)
- [Language and grammar](docs/language.md)
- [Source adoption (0.7): rules, measured limits and BIR provenance](docs/source-adoption.md)
- [Contracts, interval proofs and effects (0.6)](docs/contracts-effects.md)
- [BIR semantics and implementation](docs/bir.md)
- [Cross-language library bridges](docs/interop.md)
- [Real-library audit](docs/library-audit.md)
- [Experimental evidence](docs/experiments.md)
- [Architectural decisions](docs/architecture.md)
- [Research directions beyond interoperability](docs/research-directions.md)
- [Roadmap](docs/roadmap.md)

The test suites cover the standalone engine, frozen editions and external adapters. [Compatibility tests](https://github.com/Jtensetti/B/actions/workflows/native-engine.yml) · [Library and language tests](https://github.com/Jtensetti/B/actions/workflows/ci.yml).

MIT licensed.
