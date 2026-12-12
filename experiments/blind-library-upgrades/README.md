# Independent handoff

The [protocol](PROTOCOL.md) requires 300/300 attributed detections at this sample size (one-sided exact 95% lower bound 0.990064) and 300/300 accepted controls. The 297 count alone in [confirmatory-1](confirmatory-1/PLAN.md) cannot pass that bound. The [upstream series](upstream-1/PLAN.md) fixes engine `e747a18d4ae297c143acbddee664f4421118f034`. Neither series measures a later release by implication.

Only the independent custodian prepares the 600 cases. Keep the oracle and witnesses outside Git until the observations and digest are public. Use the engine fixed under the selected plan. In this directory, before the one-use push, run the following in a private checkout with `SERIES`, `ENGINE` and `PRIVATE` set.

```sh
python evaluate.py register "$SERIES/cases" --cohort confirmatory --engine-revision "$ENGINE" \
  --plan "$SERIES/PLAN.md" --oracle-sha256 "$(sha256sum "$PRIVATE/oracle.json" | cut -d' ' -f1)" \
  --out "$SERIES/registration.json"
```

Commit the unlabeled cases, registration and custody record privately. Include the registered `versions.json` and hashed `requirements.lock` for upstream. Git ignores `node_modules/`, so explicitly stage the reviewed npm fixture files with `git add -f`. Then check the **commit**, including its ignored-file coverage.

```sh
python blind_preflight.py "$SERIES"
git ls-remote origin "refs/tags/studies/blind-$SERIES-started" "refs/heads/custody/blind-$SERIES*"
```

Review all outgoing commits for disclosure. Stop on existing study refs and reconcile custody first. The preflight checks local inputs only. It never invokes a provider, claims a run or certifies independence. Independently timestamp the registration and push the verified commit once to the printed destination. [Actions](../../.github/workflows/blind-confirmatory.yml) consumes the attempt even on failure. Preserve interruptions without retries. After public observation commitment, unseal and run [the registered score command](PROTOCOL.md) with the previously published digest.

## Confirmatory release check

After publication of the observations digest and disclosure of the labels,
fetch `origin/main` and the one-use study tag. Supply the published hashes
and the digest of the independently reviewed custody record. In this directory:

```sh
git fetch origin main refs/tags/studies/blind-confirmatory-1-started:refs/tags/studies/blind-confirmatory-1-started
python release_score.py observations.json oracle.json --release "$(git rev-parse origin/main)" \
  --registration-sha256 "$REGISTRATION_SHA" --custody-sha256 "$CUSTODY_SHA" \
  --observations-sha256 "$OBSERVATIONS_SHA" --out score.json
```

This replays the locked scorer against the tagged registration without
executing providers. It preserves failed scores and exits nonzero for a
failed numeric gate or mismatched evidence. A pass still requires independent
review of sampling, custody and publication order.
