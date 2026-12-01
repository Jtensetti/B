# Upstream release pairs, series 1

This plan binds a public sampling frame **before enrollment**. Its frame contains 3,728 real upstream archive pairs. None is an enrolled client, labeled case or checker observation yet. The earlier synthetic pilot's twelve inputs are ineligible.

## Population and chronology

Use the original upstream source archives carried by Debian Bookworm on 2023-06-12 at 00:00 UTC and Trixie on 2025-08-11 at 00:00 UTC. The unit is a single upstream change between the two releases affecting a separately established deterministic consumer contract. The study is limited to the public distribution, represented source layouts and APIs for which a pre-existing, testable baseline contract can be recovered. It estimates conditional performance among faults and clean upgrades in that frame. It cannot estimate a real-world fault prevalence from equal-sized fault and control groups.

The case designer is a separate evaluation session. It has inspected the public protocol, assessor, published pilot and documentation and has not developed or inspected the B checker implementation. No external sponsorship was supplied to this session. A B developer can operate the registered engine. The operator may see the population and public screening rules. The custodian keeps new cases and labels private until their respective publication steps. Publish this plan and record its Git revision before screening a source archive. Record who performed custody and the links/timestamps of the plan, baseline seal, enrollment, application to run, observations and eventual oracle disclosure. All these steps precede any tuning on this series.

## Frame commitment

Use these exact files from the timestamped [Debian archive](https://snapshot.debian.org/). Each signed Release file lists the bytes and SHA-256 of `main/source/Sources.xz`. Archive signatures were verified with the Debian archive keyring; at least two valid archive signatures were observed for each release.

| Suite | UTC snapshot | Release SHA-256 | Sources.xz SHA-256 |
| --- | --- | --- | --- |
| bookworm | 20230612T000000Z | 010b226303e531b2ca0d268079228b6667418b8ad021d6c126374837ad327055 | d1d5103c4ddd76196acc292e90fd0ffece1fe0d04408ab544633f25568e6cb19 |
| trixie | 20250811T000000Z | 48f25c1f582c50b7d43d37481d999c2e5337596d9489f2ae33144e14afe4a1d9 | bbf0ca1b794a8b9d717dd67e91de32831c88d295fbb39c6e83ee9bd48d721eb5 |

For each row, fetch `https://snapshot.debian.org/archive/debian/{snapshot}/dists/{suite}/` followed by `Release`, `Release.gpg` or `main/source/Sources.xz`. Reconstruct the complete, ordered pair manifest from local copies of the indexes.

```sh
python frame.py INDEX_DIRECTORY --out upstream-frame.jsonl
```

The expected file has 3,728 JSON lines and SHA-256 `c1343f443e371272d71ec609ab13c44bb587c8ed8a0714e90f8a31e96dec178a`. Each row includes the two full source URLs, Debian versions, sizes and SHA-256 digests. Both source records must identify a single original tarball in the supported compression formats (gzip, bzip2 or xz), up to 32 MiB each, and a binary package with an ecosystem prefix given in frame.py. The two tarballs must differ. Multiple source records for the same name in one suite are excluded. The constant seed and SHA-256 ordering in frame.py fix the order before any labels exist.

## Screen the baseline first

1. Inspect upstream sources from the old column in fixed frame order. Retain the archive checksum, paths and source excerpts with license notices. Admit only public standalone operations directly usable by B 0.37 through Python, npm, Go, Rust or .NET. The baseline must come with a pre-existing deterministic contract that covers at least one concrete call. Accept exact result or documented exception-kind assertions in old upstream tests, executable documentation or examples. Exclude clock, network, randomness, external service and machine-specific results. Record a reason for every exclusion including unsupported layouts, missing pre-existing assertions and unusable build dependencies.
2. Within each project enumerate eligible operations in ascending UTF-8 byte order of the archive-relative provider path and then qualified operation name. Select the first eligible operation. Take **all** independently established finite literal calls and their expected results or exception kinds for that operation that the historical material specifies. Record each source location. Do not invent a contract from candidate output or broaden it to make an update faulty. If old evidence contradicts itself, record and exclude the project.
3. Build an ordinary B client that imports and calls that operation. Preserve the upstream provider's actual executable code (including necessary helpers and interfaces), old public tests and license/provenance in the custody record. No new behavior or invented type stub may be attributed to upstream. A minimal relocation to the reproducible local project path must be recorded and shared by old and new fixtures. Freeze the complete program, old provider files, documented contract and calibration inputs as a separate seal before candidate source is opened. Use every even-indexed call, starting at index zero, from the sorted unique canonical JSON argument lists as calibration. Other contract inputs remain possible private witnesses.
4. Only after publication of the baseline seal, inspect the new archives for those frozen consumers. Apply the same provider extraction rule. Only replacements usable in the v1 source-overlay format qualify. Preserve the old and new upstream path and file digest for each replacement. Establish each fault witness by direct independent provider execution or a documented, independently verified interface change. Certify a control against the full finite contract and callable interface, including inputs withheld from B's calibration. If the upgrade cannot be labeled independently of B, record it as unclassifiable during screening. Never use candidate checker outputs in screening.

Screening hosts use Linux x86-64, CPython 3.12, Node 24, Go 1.24, Rust stable and .NET 8 for the applicable host. Record exact patch versions, dependency hashes, OS image and build helpers in the custody seal before enrollment. Share these versions with the measurement host. Missing tools or failed baselines **after** enrollment remain in the denominator. The custodian reviews third-party package code before any provider execution in an isolated disposable environment. Neither the custodian nor the operator runs the B client during measurement.

## Enrollment and disclosure

Take the first 300 classifiable independent faults and the first 300 classifiable independent controls in fixed frame order. Screen the full ordered prefix necessary to reach both quotas; if a quota is unattainable, publish the shortfall. No extra candidates may be added to the sealed frame. Limit to one unit per upstream project, downstream client and common root change, using upstream project identity, relevant source diffs and provenance across vendored copies, renamings and forks. Keep the earliest in rank when two units share a root. Report screening counts, skipped reasons and cross-project clustering by host, shared implementation and change mechanism. If independence cannot be justified, publish only finite-corpus estimates.

Assign random opaque IDs after enrollment. Record a specific expected cause, operation and allowed diagnostic for each true fault using [the assessor's public protocol](../PROTOCOL.md). Seal all files and the private oracle with evaluate.py register. The engine is fixed at `e747a18d4ae297c143acbddee664f4421118f034`. Bind the exact method, plan, cases and oracle digests to an independently timestamped registration. Publish the unlabeled cases and registration. Keep witnesses, raw oracle and mappings to labels in private custody. No public oracle branch may exist before publication of observations.

Record a one-use attempt marker on the durable remote before launching the engine. Perform exactly one measurement using evaluate.py from the registered method. Publish observations and their SHA-256 (or a terminal interruption with all missing observations accounted for). Reveal the original private oracle only after the observation commitment. Run score with the published digest and retain per-case evidence, family and host breakdowns, rejected controls, unresolved units and all denominator counts on main. No retry, fixture replacement or repair is eligible for this series.

The gate is the one-sided exact 95% sensitivity lower bound of at least 0.99 in PROTOCOL.md, an attributed pre-start rejection for at least 99% of faults, and acceptance of all controls. With this fixed size it requires **300/300 attributed detections and 300/300 accepted controls**. Mark a failed measured endpoint as failed. Record an incomplete enrollment or an interrupted study as such. Any subsequent attempt uses a new registration and new cases.
