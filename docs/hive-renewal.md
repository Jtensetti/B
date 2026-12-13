# Renew a Hive after withdrawing a dependency or engine

`bvm renew-hive` replays a replacement against the exact whole-program cases
approved at publication. The owner supplies a trusted current engine, the
latest receipt and its trusted SHA-256, the original cases file, and the
replacement and its trusted SHA-256. A renewal can proceed after the old
program, old engine, source and build tools have been removed.

## Record the first approval

While both deliveries are still trusted, use the
[whole-program publication check](bpack.md#build-and-run) with
`--for-renewal`. For an initial deployment with one trusted archive, use that
archive and its pin in both positions. The check will execute it twice per case.

```sh
bvm check-hive-stdio "$OLD_SHA=old.hive" "$NEW_SHA=candidate.hive" \
  "$CASES_SHA=cases.json" --publish release.hive --for-renewal > approval.json
```

The cases file holds one to eight UTF-8 observations, up to 1 MiB in total.
Each pins stdin, stdout, stderr and the expected success or error status.
For example, a program computing a rate with a nonnegative input could use

```json
[
  {"stdin":"41\n","stdout":"82\n"},
  {"stdin":"-1\n","stdout":"","stderr":"E_CONTRACT: Precondition of rate failed\n"}
]
```

On success, preserve the exact bytes of both files. Record the SHA-256 of
`approval.json` in the owner's trusted release system. A receipt is unsigned.
A party that can replace both a receipt and its trusted digest can supply
different observations or an older approval.

The option creates a `bee-hive-publication-v2` receipt. The default v1 command
and existing `run` and `verify` flows remain available. A v1 receipt lacks the
approved entry point, arguments and requirements. Renewal refuses to infer
these from a candidate. Create the first v2 approval while the original
program is still safe to run.

## Publish a replacement

Use a new delivery path and a new receipt path for each operation. In this
example `BAD_LIBRARY_SHA` identifies the bytes of a withdrawn library as listed
in a trusted inventory. Multiple `--deny-sha256 HEX` pairs are allowed.

```sh
bvm renew-hive "$APPROVAL_SHA=approval.json" "$FIX_SHA=fixed.hive" cases.json \
  --deny-sha256 "$BAD_LIBRARY_SHA" --publish next.hive > next.json
```

The cases file is checked against the digest and count in the previous
receipt. An optional `--cases-sha256 HEX` also requires the policy's own
pin to agree with the receipt before loading the test data. Reformatting
the file changes the digest. The candidate must retain a
single matching target, language edition, delivery kind, launch command and
set of declared external requirements. Changing a command argument or
adding a requirement requires a fresh approval. Replacing just the engine
is possible by supplying the unchanged archive under the new trusted engine.
At least the delivery or engine must change.

Only the candidate runs during renewal. Before replay, the command rejects
denied SHA-256 values for the active engine, complete candidate and each
declared payload, including non-executable assets. When an engine or
delivery changes, its prior digest is retired. The initial comparison
baseline is also retired if different. These digests and the supplied
denials carry forward. Denying a retired archive alone cannot detect
repackaged content. Deny a vulnerable member's own digest to block that
member in other archives.

The command runs each case with an empty tool PATH, a fresh working
directory and cache, and a shared 20-second replay limit. It compares all
observed output and exit statuses. Only a passing candidate is linked into
place at a new path on a filesystem supporting hard links. Check the exit
status before trusting stdout. If writing the receipt fails after the link,
the new file can exist without an approval.

## Use the latest approval

Record the SHA-256 of `next.json` as the current trusted approval. For another
renewal supply that receipt and digest in the first position and the original
cases file in the third. The receipt includes the hash of its predecessor,
the previous engine and delivery digests, the accumulated denial list and
the original launch digest. No earlier receipt is required during replay.
The maximum v2 receipt size is 1 MiB.

```sh
bvm verify --publication "$NEXT_SHA=next.json" next.hive
bvm run --publication "$NEXT_SHA=next.json" next.hive
```

Both commands require the exact engine identified by the latest receipt.
A renewed receipt refuses `--baseline`. A v2 receipt also refuses additional
program arguments. Self-contained Linux native Hives use executable output
names without a Hive extension. Verify the executable with `verify` and
launch it directly. The publisher checks the launcher prefix against the
current engine for these executables and recognized Bee executables used
as archive entry points. Repack an executable snapshot with the new
engine before renewing it.

The `renewal` object records the evidence for the next update.

| Field | Meaning |
| --- | --- |
| `launch_sha256` | Digest of the original launch contract, also present on the initial approval |
| `previous_receipt_sha256` | SHA-256 of the entire preceding receipt file |
| `previous_engine_sha256` | Engine that issued the preceding receipt |
| `deny_sha256` | Sorted, deduplicated lowercase SHA-256 values retired by this and prior renewals |

The last three fields appear only after a renewal. The top-level
`baseline_sha256` then identifies the preceding delivery. The launch digest
uses Go's compact JSON encoding with the fields `edition`, `os`, `arch`,
`standalone`, `entry`, `args` and `external_requirements` in that order.
Arguments retain their order. Requirements are sorted and deduplicated.
Empty lists encode as `[]`.

## Limits

- Keep the latest trusted approval outside the candidate's control. There
  is no central revocation service. A separate copy of a historical receipt
  with its original pin can still authorize its historical delivery.
- The owner must supply trusted code, a reviewed replacement and any known
  withdrawn member hashes. The engine is already running when it checks
  policy. Programs retain the user's filesystem and network permissions.
- Matching these cases covers only the supplied observations. It gives no
  guarantee about other inputs, side effects, time, external services,
  undeclared dependencies or libraries nested inside a payload. A change
  in bytes alone gives no assurance that a vulnerability was fixed.
