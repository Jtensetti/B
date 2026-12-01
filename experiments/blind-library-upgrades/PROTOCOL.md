# Blind dependency-upgrade evaluation, version 1

This protocol measures the installed B checker's ability to reject a contract-breaking dependency upgrade **before starting the client** while accepting compatible upgrades. It does not evaluate arbitrary bugs inside the client. A single measured unit is one independently selected provider update, a fixed baseline consumer and its already established deterministic contract. Replaying a mutation across 100 consumers does not create 100 independent updates.

## Registration and custody

1. An evaluator defines the target population, dates, selection frame, sampling and exclusion rules, version and host matrix, contract definition, funding/authorship and deduplication rule. Specify the number of cases and controls, stopping rule and handling of shared providers **before selecting the test set**. Commit the written plan to an append-only or independently timestamped record. Record how each change was classified against the consumer's independently established contract. A plan that chooses examples by hand or tests one provider family supports only finite-corpus results.
2. Freeze the complete client, its trusted provider and calibration inputs separately from candidate selection. Exclude changes that satisfy the stated contract from the fault population. A true fault can occur on a valid input outside the finite calibration examples. The custodian retains a concrete distinguishing witness or, for clean changes, an independent rationale that the recorded contract still holds. Cover both real upstream changes and synthetic mutations if the population includes both; report the strata separately.
3. A custodian independent of checker development prepares opaque IDs, the full unlabeled fixture tree and a private oracle. Exactly one label per ID. The evaluator's registration binds every fixture file path and exact bytes, all case IDs, the raw oracle and plan SHA-256, Git revision of the B engine, and the assessor code and this protocol. Publish the registration and its hash before measurement. Keep the labels separate. Controlled, isolated, disposable hosts and reviewed providers are required operationally: ordinary dependency probes execute provider code.
4. An operator runs measurement **once** against the frozen engine. Publish the exact observations file or its independently timestamped hash before revealing labels. Record CPU/OS and versions of runtime, dependencies and build helpers in the study record. No conditioning, tuning, retries after seeing labels, replacement cases or optional stopping. Record interrupted studies and missing toolchains. Any later repair is a different study. Machine hashes bind bytes, not chronology, independence, truth of the labels or representativeness. Preserve the external custody trail for those claims.

## Fixture and command format

Run with the same Python environment that can run the target B distribution and required host toolchains.

    cases/<opaque-id>/baseline/main.bee
    cases/<opaque-id>/baseline/fees.py
    cases/<opaque-id>/inputs.json
    cases/<opaque-id>/candidate/fees.py

The candidate overlay replaces existing provider source files only. It can replace an existing Python stub alongside the implementation. Source overlays support Python, npm, Go, Rust and .NET where the selected B distribution and installed tools support the required API; the corpus must document which hosts were actually tested. Unchanged provider files may be omitted from the overlay. An identical replacement is allowed as a clean control. Symbol removal is represented by a provider that no longer defines it. Version 1 does not measure deleting a whole provider file, migrating a published binary distribution, or arbitrary new provider layouts. Use another preregistered method for those populations. Supply installed external dependencies in the study environment. No symlinks, bytecode caches or supplied client API locks. A case contains an ordinary B application and a B qualification inputs object, e.g. `{"py:fees.rate":[[3],[0]]}`. A clean strict baseline must pass. Missing tools and failed baselines remain in the denominator.

The custodian's separately held UTF-8 JSON oracle has this shape. A real custodian retains the witness and provenance alongside each entry or in the sealed study record.

    {"cases":[
      {"id":"A7","kind":"fault","family":"scale","group":"unique-upstream-change",
       "diagnostics":[{"code":"E_API_BEHAVIOR","symbol":"py:fees.rate"}]},
      {"id":"B2","kind":"control","family":"refactoring","group":"unique-clean-change"}
    ]}

Qualified operation names are exact identifiers, using their fully qualified import path or the checked client alias as the diagnostic requires. Use unique symbols per study case. Each anticipated pair describes the **actual fault**. Add `detail` when needed to exclude an unrelated same-symbol diagnosis. For generic `E_FOREIGN` the custodian must supply a cause-specific detail, such as a changed signature. For `E_API_OBSERVATION` require the specific observed contract violation as the exact exception-message suffix. Missing hosts, malformed fixtures, timeouts, tracebacks, unstable baselines and unrelated build failures cannot be credited. For example, an expected sign error and an inability to launch a dependency are different outcomes. A provider emitting forged checker output is outside the trusted-corpus assumption.

    python evaluate.py register CASES --cohort pilot --engine-revision GIT_SHA \
        --plan PLAN.md --oracle-sha256 ORACLE_SHA --out registration.json
    python evaluate.py measure registration.json CASES --engine-root CLEAN_B_REPO \
        --out observations.json
    python evaluate.py score registration.json observations.json oracle.json \
        --observations-sha256 PUBLIC_OBSERVATIONS_SHA --out score.json

The operator runs `b qualify main.bee --cases inputs.json` on baseline sources, followed by `b check main.bee --strict`. Then a fresh copy of the same baseline with the locked oracle and candidate provider overlay receives the same `b check`. The client is never started. Capture separate subprocess status, stderr and stdout. Commands time out after 180 seconds each. Candidate `check` can execute isolated provider operations. Fresh processes and copies avoid reusing Python bytecode across provider revisions. Use an empty, clean worktree for the frozen engine and install all its pinned dependencies in the selected environment.

## Primary endpoint

Count all enrolled faulty and clean updates. A specific attributed rejection on a fault earns one detection. Label static type/arity/foreign-interface/signature rejections separately from isolated behavior or observation rejections. An accepted fault is missed; a failure without the correct operation, cause and diagnostic is unattributed or unresolved. Both reduce sensitivity. A correct control passes only if calibration, clean check and candidate check all succeed. Publish per-case outcomes, totals by family, tooling failures and all false rejections. The calibration inputs and independent oracle witness need not coincide.

A confirmatory claim requires a prospectively sampled population with independent root causes, at least 300 independent faulty changes, at least 300 representative correct controls (all accepted) and a one-sided exact 95% binomial lower limit of at least 0.99 for sensitivity. At 300/300 that limit is 0.05^(1/300), about 0.990064. Dependence through providers, clients or mutation families must be assessed by the custodian. Repeated fault-group IDs preclude the binomial assessment. A clustered sampling frame needs a separate preregistered analysis. The machine returns a *conditional* numeric gate, never an attestation of independent sampling. A synthetic or convenience pilot gets an observed fraction only, even when it passes every example. Track historical library-upgrades results separately.
