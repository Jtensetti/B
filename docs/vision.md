# B: a sibling of the old languages

## What counts as progress for Bee

The primary author and reader may be a model. A human maintainer still
needs to understand, verify, change and take ownership of what it ships.
Report each outcome separately. A win in one row cannot compensate for a
wrong result, an unsafe update or a missing integration.

| Objective | Evidence worth collecting |
| --- | --- |
| AI development | On unseen repositories, measure correct first attempts, wrong accepted changes, input and output tokens including retries, tool time and total cost per correct change. Include different models and handoffs between them. |
| Human and mixed teams | Give an unfamiliar maintainer an existing app. Measure successful setup, time to diagnose and change it, review mistakes, debugger use and accessibility of the tooling. |
| Universal library access | Track packages, versions, exported operations, data shapes, callbacks, errors, concurrency and platforms. Test actual calls and failure semantics against the original host. Count unsupported combinations explicitly. Keep coverage of the original host separate from portable, host-free execution. |
| Preservation and updates | Recreate the approved bytes with an empty cache and absent build tools. Keep the original unchanged. Separately test a patched candidate under the same contracts, with rollback rules and an explicit refusal to execute withdrawn code. Track remaining OS, device and service dependencies and any manual work per upgrade. |
| Performance and cost | Compare equivalent correct programs under matched resources. Report build time, cold and warm starts, throughput, tail latency, memory, energy and total cost per completed job. Publish fallback paths and slower results. |
| Small deployments | Count source, Comb, compressed Hive, engine, foreign runtimes, installed footprint and peak working set. Report the first installation and the marginal cost of each additional program. |
| Independent language and tools | Give each layer a versioned contract and conformance tests. Bootstrapping starts with the [compiler written in Bee](../bootstrap/README.md). Extend coverage to the full grammar, BIR/Comb readers and writers, Hive operations and Pollen tooling. Track the remaining non-Bee implementation and runtime dependencies. |
| Operational quality | Include deterministic builds, diagnostic precision, portability, isolation, provenance, observability, concurrent use, crash recovery and data migration in release checks. Record regressions and exclusions. |

These are targets for future studies. The registered trials below retain
their original scopes, populations and thresholds.

## Long-term goal

B defines its own grammar, rules, type inference, intermediate representation and execution semantics. The aim is to let programs reuse libraries across ecosystems while catching mistakes in dimensions, contracts, decisions and boundary behavior as early as possible. Explicit annotations remain available where an interface needs them. The implementation currently supports subsets of five ecosystems.

The long-term targets are to prevent more mistakes before execution and require fewer model output tokens than any other language, to compile and run efficiently, and to use arbitrary existing libraries reliably. Dimensions, effects and contracts let B reject particular classes of mistakes when the program or an imported interface supplies the relevant facts. Runtime throughput, memory use, compilation time and adapter overhead each require separate measurements.

The current pre-registered study tests a narrower milestone against five peer languages. Its correctness threshold is parity on hidden outputs plus an advantage on seeded boundary faults. Meeting all four conditions would establish the result for the tasks, libraries and languages tested.

1. **Several relatives.** On at least three different tasks, a model starts from an empty file and builds a working program that uses libraries from at least three of the five ecosystems (Python, .NET, npm, Go, Rust). It then carries the program through at least five changes. Every task has at least three solvers per language.
2. **No more errors.** Summed over all tasks, B delivers no more wrong results on hidden fixtures than the best of typed Python, C#, TypeScript, Go and Rust, each used alone with its own libraries.
3. **Less work.** Summed over all tasks, B uses fewer output tokens than each of the five languages.
4. **Fewer faults reach run time.** On the finished programs, a pre-registered set of seeded border faults is injected into every language's version: a wrong unit, a wrong currency, a changed library behavior and a drifted signature. B rejects at least 80 % of them before the program runs. Each of the five languages rejects fewer.

Each condition is measured, not claimed. A trial that fails a condition is reported as a failure. Condition 4 exists because eight trials showed that models make almost no errors on tasks of this size in any language. Whether a language stops a fault before it runs can still be measured, by injecting the faults, without waiting for a model to make them.

## Permanent compatibility

The [six-condition permanence goal and evidence](../experiments/permanence/GOAL.md) records the current release requirements and the outcome of each registered series.

A published B program should keep working without source changes when its owner updates the tools. Source editions retain their historical rules. Distributable pure B executables carry their engine and program together. The compatibility tests exercise frozen sources, previously emitted BIR files and a packaged application. [Compatibility contract](compatibility.md)

## The sibling principle

Every proposed feature is sorted into one of three kinds before anything is built.

| Kind | Owned by | Examples | Rule |
| --- | --- | --- | --- |
| **Grammar** | B | decisions as source (`example`, `also`, `was`, `keeping`, `like`), questions (`b ask`), dimensions, checks across language borders | Build it in B. It is why B exists. |
| **Vocabulary** | the relatives | unit tables, date arithmetic, time zones, currencies, parsing, HTTP, numerics | Borrow it through an adapter. Never copy it into B. |
| **Core words** | B, kept small | weekdays, the SI base units, `kr` | Built in only if it never changes and almost every program needs it. |

A feature that fits none of these kinds is not built. Vocabulary that B has already copied (parts of the unit table and the calendar functions) shrinks as borrowing covers it.

## Why a sibling can do what neither parent can

Python and C# each check their own code. Neither can see that a Python function measuring in feet receives meters from C#. Neither can treat a library's behavior as a checked fact at upgrade time. B sees every side of the border:

- **Dimensions at the border.** A foreign function is declared once with its units, `foreign aviation.takeoff(Speed[knot]) -> Length[ft]`. B converts at every call and rejects a wrong dimension before the program runs.
- **Decisions about libraries.** The compiler checks the units and types of an imported example. Its behavior is exercised when execution reaches the example or when `b check --library-examples` runs.
- **Questions instead of guesses.** When a request leaves a case open, B finds the concrete input and asks, whatever language the implementation lives in.

## Measured so far

Two independent experiment series use different measures of work. [The B 0.20.1 lifecycle study](../experiments/sibling-study/README.md) counts tokens in saved code changes and reports the lowest aggregate for B. The [registered sibling trial](../experiments/sibling/DESIGN.md) counts tokens from entire solver sessions. After tasks A and B, B has 476,511 output tokens and zero wrong outputs. Four other languages have lower token totals. The [in-session task C](../experiments/sibling/task-c/in-session/README.md) departed from the registered collection and is reported separately. In the [upstream mutation test](../experiments/sibling/border/RESULTS.md) B 0.32 detected 6/24 faults. The distinct [lock-and-probe benchmark](../experiments/false-friends/README.md) recorded 25/25. These are historical results for the specified versions and commands.

Eight trials ([journey](../experiments/journey/README.md), [shipping](../experiments/shipping/README.md), [releases and changes](../experiments/releases/README.md), [ambiguity](../experiments/ambiguity/PREREGISTRATION.md), [upgrade](../experiments/upgrade/PREREGISTRATION.md), [cross-cutting changes](../experiments/crosscut/PREREGISTRATION.md), [long run](../experiments/longrun/PREREGISTRATION.md)), with 34 solver runs, produced no substantive wrong output in either language. B's total output tokens ranged from 0.55 times Python's, when it borrowed an npm library that Python had to reimplement, to 3.6 times, when it had nothing to borrow and the model first had to learn B. In the three latest trials, after the guide for models, the ratio was 1.37, 0.89 and 1.03. The goal is not met.

The ambiguity trial was pre-registered to test B's strongest claim about errors: that `also` and `b ask` prevent wrong readings of ambiguous changes. It failed its kill criterion. Every solver in both languages chose the owner's reading without asking, because a well-factored first build already encoded the analogy the change relied on. B therefore no longer claims to reduce errors in changes. The upgrade trial, also pre-registered, failed in the same way. A library silently began returning prices including VAT. Every solver in both languages noticed it during the next change and corrected it, and none had written a check on the library. With today's models and tasks of this size, "fewer errors" has not been measurable. A third design, cross-cutting changes in an inherited seven-module program, was first run with typed Python alone as a calibration. It produced no substantive errors either, so the B stage was not run. The long-run calibration then took typed Python through a build from an empty file and eight interacting changes. It delivered 0 wrong units out of 1 908. A measured advantage on wrong outputs requires a task on which careful solvers in a comparison language actually deliver wrong results. Choosing a task because Python fails on it would not measure B.

## Milestones

Each milestone has a kill criterion. If it fails, the mechanism stays a standalone tool and the language does not grow.

1. **Units across the border.** Unit-annotated foreign signatures for Python, .NET and npm, plus unit vocabulary borrowed from pint (Python) when it is installed. *Kill:* the annotations cost more lines than the conversion bugs they prevent in a realistic multi-library program.
2. **Decisions about libraries.** `example` and `keeping` on imported functions, checked at build time, with a report when a dependency's behavior changes. *Kill:* foreign evaluation is too slow or too nondeterministic to run on every build.
3. **Records and data.** Records, tables of rows and finite types, so that decisions can be about a booking or an order. Data arrives through borrowed readers (JSON, CSV, HTTP). *Kill:* the type checker grows faster than the code it removes from real programs.
4. **Exact money.** Money as exact decimals at runtime, borrowed from Python's `decimal` or .NET's `decimal`. *Kill:* the boundary cost exceeds the rounding errors it removes.
5. **The journey trial.** A model gets an empty file, a brief and a simulated owner, and builds a program that uses libraries from two ecosystems. Then it carries the program through five changes. The comparison is typed Python, or C#, plus tests. Count wrong results, questions, owner lines, tokens and time. *Kill:* B does not deliver fewer wrong results at comparable total cost. Then B's mechanisms become tools for those languages instead.

## Working protocol

So that the work can continue without check-ins:

1. Take the lowest unfinished milestone. Within it, do the step that unblocks the most of the next one.
2. Sort every new idea into grammar, vocabulary or core words. Borrow vocabulary, and do not copy a library.
3. Finish every step with tests, an honest note of what was not verified, updated docs and a pushed commit.
4. Report negative results as plainly as positive ones. A blocked tool, such as an install that is not permitted, is reported, not worked around.
5. Stop and ask only for decisions that belong to the owner: scope, priorities, or anything that leaves the repository.

## What exists

- **Grammar:** executable changes (`also`, `keeping`, `like`), [precedent questions](precedent-questions.md), [functions from examples](examples.md) with questions, `was`, `domain`, `group`, [dimension checking](units.md), membership tests.
- **Vocabulary through adapters:** supported Python, npm, .NET, Go and Rust interfaces ([interop](interop.md)), Python source adoption, unit-annotated foreign signatures, units borrowed from pint ([units](units.md#across-language-borders)), and examples of imported functions checked after upgrades ([decisions about libraries](library-examples.md)).
- **Core words, plus copied vocabulary to shrink:** [`know calendar`, `know kalender`, `know physics`, `know currencies`](knowledge.md), and a 127-unit table.

The most relevant measured results are the [hidden-policy experiment](../experiments/decisions/README.md), which compares B's questions with random examples, and the [knowledge comparison](knowledge.md). All experiments are listed in [experiments](experiments.md).

## What B will not claim

- B cannot know what the owner means beyond the cases the program and the answers contain.
- An adapter's signature is an assumption about a library, not a proof of its behavior, until an example checks it.
- Fewer source lines do not by themselves mean fewer tokens or lower cost.

## Release requirements for independent builds and libraries

A published B program keeps the meaning defined by its edition. A future toolchain must be able to build its unchanged source and a future engine must be able to run its published BIR. Given the same inputs and dependencies, the defined results and effects must agree. A new language rule that changes existing behavior requires an explicit choice.

- A B installation should build and run pure source offline on a machine with no Python, Node or Go installed. Test fresh source, historical source with nonempty input, and a self-contained executable. Record which implementations are required inside the compiler as well as on the user's machine.
- An application and each B library keep their own edition. Test an unchanged older client with two releases of a dependency, including a newer language edition, a private helper and a breaking API or behavioral change. A failed build must leave the last good output intact.
- On registered upgrades of libraries, the target is detection of at least 99% of faults before starting the candidate application, with all correct controls accepted. Report static checks separately from isolated calls to the dependency. A missing tool, rejected clean control or unrelated build failure does not count as a detection. Keep existing signed-off results and denominators. Report external library reach, full-session model tokens and performance separately.

The release checks rebuild archived sources directly, run a mixed-edition consumer with real input, preserve NumPy interoperability and measure dependency upgrade detection. [Compatibility examples](compatibility.md) · [Registered B, Go and Rust results](../experiments/library-upgrades/RESULTS.md).

### Conditions for a comparative claim

B aims to preserve each published program's specified meaning on every platform to which the engine is ported. Each release must identify the OS and CPU combinations actually tested. For the same declared inputs, effects and host conditions, rebuild the unchanged source under its edition and separately run original BIR. Include a clean offline machine for pure code. An owner can keep a sealed provider or explicitly adopt a compatible provider or checked adapter. A rejected candidate must leave the working delivery usable.

Claim a comparative advantage only when all three results hold together.

1. In a preregistered independent sample of contract-breaking upgrades, detect at least 99% before client startup, accept every correct control and report the scope of the population estimate. The blind protocol specifies attribution, uncertainty and separate reporting of static and isolated checks. [Protocol and pilot](../experiments/blind-library-upgrades/pilot/README.md)
2. Execute substantial workloads through real libraries within predetermined elapsed-time and peak-memory budgets. Publish the outcomes of direct calls to the same APIs with the same data. Track packages, operations, external hosts and platforms actually exercised. [Scientific library workloads](../experiments/large-library-workloads/README.md)
3. On the same registered maintenance tasks, match or beat the best hidden correctness score and use fewer total model output tokens than each of typed Python, C#, TypeScript, Go and Rust. Include every solver response and correction. The historical registered seed-fault criterion above keeps its own denominator. [Sibling trial](../experiments/sibling/DESIGN.md)
