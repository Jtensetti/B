# Confirmatory series 1: sampling plan

Written by the evaluator on 2026-12-01, before any case exists, under [PROTOCOL.md](../PROTOCOL.md) version 1. The custodian follows it and records every deviation in `CUSTODY.md`.

## Roles

- **Evaluator and operator:** the B developer's session. It wrote this plan and the checker. It does not see any case, candidate, witness or label before the registration is committed, and it does not change the plan afterwards.
- **Custodian:** a separate session that does not develop B's checks. It writes the consumers, the baseline and candidate libraries, the declared inputs, the witnesses and the oracle. It does not edit anything under `b_lang/`, `dotnet/`, `go/`, `rust/` or `experiments/blind-library-upgrades/evaluate.py`.
- **Measurement:** one run of `evaluate.py measure` in GitHub Actions, at the registered engine revision, on the commit that adds the registration. Its observations file and SHA-256 are published before the oracle.

## Population

Upgrades of small business libraries that a B application calls through `py:`, `js:` (npm package in `node_modules`), `go:`, `rust:` or `cs:`. Typical domains are prices, fees, taxes, dates and calendars, units, text normalization, parsing, validation, scoring, routing and collections. Each case is one consumer, one baseline library and one candidate release of that library.

## Contract

The consumer's contract with the library consists of the following:

1. **Interface.** These are the operations the B program calls, with the foreign signatures B checks.
2. **Declared domain.** This is the input set the consumer declares in `inputs.json`. It can be given as explicit argument lists, an `int_range`, or a `grid`; see [docs/compatibility.md](../../../docs/compatibility.md).
3. **Results on that domain.** These are the exact results the trusted baseline gives, or the kind of error it raises: the Python exception class, `ForeignError` for an error from Go, Rust or C#, or `NodeError` for a JavaScript exception. Each call must return within 30 seconds.

The domain must be written as an owner would write it for the consumer's real use, **before** the candidate exists. It must not be chosen to include or avoid a later change.

- **Fault (contract breach).** The candidate does at least one of the following:
  - changes a result or an error kind on at least one declared input;
  - stops returning within 30 seconds on a declared input;
  - removes a called operation;
  - adds a required parameter;
  - changes a parameter or result type that B maps;
  - removes an optional parameter the consumer uses.
- **Control (correct upgrade).** The candidate keeps all of the above. It may:
  - refactor, optimize, rename internal helpers or change comments;
  - add new operations or trailing optional parameters;
  - change error messages but not error kinds;
  - change behavior only outside the declared domain.

## Size and strata

300 faults and 300 controls, every one a distinct library and consumer. No library, consumer or change is reused across cases. Each fault has its own group ID, so there are 300 distinct fault groups.

| Host | Faults | Controls |
|---|---:|---:|
| Python (`py:`) | 120 | 120 |
| npm (`js:`) | 45 | 45 |
| Go (`go:`) | 45 | 45 |
| Rust (`rust:`) | 45 | 45 |
| .NET (`cs:`) | 45 | 45 |

Within each host, faults are spread over at least eight of these families, with no family above 25% of that host's faults:

- boundary or off-by-one;
- rounding or precision;
- unit or scale;
- sign or direction;
- default value;
- error no longer raised;
- new error on valid input;
- error kind changed;
- ordering of a list result;
- key or field change in a dictionary result;
- missing or null result;
- text casing or normalization;
- removed operation;
- new required parameter;
- changed parameter type;
- changed result type;
- removed optional parameter;
- non-termination.

Controls are spread over at least six of these families:

- refactoring;
- equivalent algorithm;
- performance or caching;
- new optional parameter;
- new operation;
- error message wording;
- documentation or comments only;
- change only outside the declared domain.

At least 15% of each host's controls must be "change only outside the declared domain".

## Case rules

- **Layout.** Follow the fixture layout in PROTOCOL.md: `cases/<id>/baseline/`, `cases/<id>/candidate/` and `cases/<id>/inputs.json`. The candidate overlay replaces existing provider source files only.
  - For npm, the library is a package under `baseline/node_modules/<name>/` with `index.js` and `index.d.ts`.
  - For Go, the library is a module directory with `go.mod`.
  - For Rust, it is a crate with `Cargo.toml` and `src/lib.rs`, and no dependencies.
  - For .NET, it is a project with a `.csproj` targeting `net8.0`.
- **Baseline.** Every baseline must pass `b qualify main.bee --cases inputs.json` followed by `b check main.bee --strict`.
- **No pre-testing of candidates.** The custodian must not run B (`b check`, `b qualify`, `b run` or any other B command) on a candidate. It establishes each witness by running the old and new library directly, in Python, Node, Go, Rust or .NET.
- **Witnesses.** Each fault has one of the following:
  - a declared input with the old and new results or error kinds;
  - a description of the interface change;
  - for non-termination, the input that does not return.

  Each control has a short rationale for why the contract holds.
- **Diagnostics.** Each fault's oracle entry lists every diagnostic that correctly describes it, using only the table in docs/compatibility.md. Each entry gives the code and the full operation name, such as `py:fees.rate` or `go:./tariff.Zone`.
  - For an `E_API_OBSERVATION`, the `detail` is the exact end of the message, which is the library's error text.
  - A fault may list both `E_API_SIGNATURE` and `E_API_BEHAVIOR` when either would correctly describe it.
- **Opaque IDs.** IDs are random six-character lowercase hex strings, assigned after all cases are written, in shuffled order.

## Registration and custody

When all 600 cases pass the baseline checks, the custodian asks the evaluator's session for the engine revision to bind. The evaluator answers with one commit SHA and does not change it afterwards. The custodian then does the following:

1. Writes `oracle.json`, `witnesses.json` and `CUSTODY.md`, and computes `sha256(oracle.json)`.
2. Runs `python evaluate.py register confirmatory-1/cases --cohort confirmatory --engine-revision <SHA> --plan confirmatory-1/PLAN.md --oracle-sha256 <hash> --out confirmatory-1/registration.json`.
3. Commits `cases/`, `registration.json` and `CUSTODY.md`, but not the oracle or witnesses, to the branch `custody/blind-confirmatory-1`, and pushes it.
4. Commits the oracle and witnesses on a separate branch, `custody/blind-confirmatory-1-oracle`, and pushes it.

The engine revision is fixed in the registration before the evaluator can see any case, so the oracle's visibility cannot change the checker that is measured.

## Endpoint

The measurement passes only if all of the following hold:

- at least 297 of the 300 faults (99%) are detected with an attributed diagnostic, and every miss, unattributed rejection and tooling failure counts against detection;
- all 300 controls are accepted;
- an unresolved case counts as a miss for a fault and as a rejection for a control.

`evaluate.py score` also reports the one-sided exact 95% lower limit. All counts are reported by host and family.
