# Hive renewal language v1

A release owner can specify a replacement, a previously approved behavior
contract and withdrawn components in a small declarative language. The
[compiler](compiler.bee) is a Bee program. It reads a policy from standard
input and writes either a JSON execution plan or a diagnostic with
`error`, `line` and `detail`. It performs no file access or publication.

## Grammar and example

Start with `hive renewal 1`. On separate lines, give exactly one `previous`,
`candidate`, `cases` and `publish`, plus up to 64 distinct `withdraw`
directives. The example uses dummy digests. Replace them with independently
approved SHA-256 values before using a real delivery.

```text
hive renewal 1
previous 1111111111111111111111111111111111111111111111111111111111111111 approval.json
candidate 2222222222222222222222222222222222222222222222222222222222222222 fixed.hive
cases 3333333333333333333333333333333333333333333333333333333333333333 cases.json
withdraw 4444444444444444444444444444444444444444444444444444444444444444
publish next.hive
```

With a trusted Preview compiler and the policy saved as `next.policy`, run

```sh
bee build bootstrap/hive-policy/compiler.bee --target hive -o policy.hive
bee run policy.hive < next.policy
```

The versioned plan includes the three pinned inputs, a sorted withdrawal
list, a publication path and an argument vector. Reject diagnostics even
if the compiler process itself exited successfully. Pass the approved
vector directly to a trusted `bvm` process in a private staging directory.
Never evaluate it as shell code or execute a plan received from an untrusted
compiler. The [renewal engine](../../docs/hive-renewal.md) checks the
receipt, case digest, replacement, launch contract and withdrawn hashes,
runs the cases and publishes only to a new path. Keep the new receipt
and its trusted digest for the next update.

## Syntax limits

Use lowercase hexadecimal hashes, spaces or tabs between words, LF or
CRLF and relative, non-overlapping paths. Files use lowercase ASCII
letters, digits, dot, underscore and hyphen. Each path component starts
with a letter or digit and is at most 80 characters. Paths are limited
to 240 characters. Drive prefixes, reserved device names, consecutive
dots and trailing dots are refused. Receipt and case files end with
`.json`. Use `.hive` or `.bpack` for archives and extensionless names for
standalone binaries. A policy has at most 128 lines and 32,768 characters.
Whitespace-only lines are ignored. Path spelling checks cannot prevent
aliases through symbolic links on disk.

The [integration test](../../tests/test_hive_renewal.py) removes prior
deliveries, compiles two orderings to one plan, checks 17 rejected policies,
publishes a candidate and verifies another input through the new receipt.
These examples cannot establish equivalence for all inputs or detect an
unknown flaw in a dependency.
