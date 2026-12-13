# Reconcile a payment journal

Run these commands from the repository root with `bvm` on your PATH.

```sh
bvm build examples/payment-reconciliation/journal.bee --edition 0.39-preview --target hive -o journal.hive
bvm run journal.hive < examples/payment-reconciliation/sample.json
```

The sample has two sales for a total of 17,500 öre and one manual refund
of 2,500 öre. The report shows a net of 15,000 öre (150 SEK).

Send one JSON array of up to 10 million payments. Each `amount_ore` is an
integer from 1 to 1,000,000,000,000. The ledger's `control_ore` must equal
the amount for a `sale` and its negative for a `refund`. Set `manual` to
`true` for a payment entered by hand and `false` otherwise.

Try changing the first two control values to `12501` and `-2501` in a copy
of the sample. The net still matches. Bee checks every payment and rejects
the entire batch without printing a report.

## When the engine streams

In 0.38 and 0.39-preview the standalone engine can fuse a top-level
`List[Record] = read_json(read_input())` with its only use in the next
`summarize` binding. An intervening `assert tally(rows) <= N` may use a
literal limit. The supported subset includes 1–32 fields of type Int, Text
or Bool and up to 32 counts and integer field sums with simple pure filters.
Other uses, linked modules and metering keep the ordinary execution path.

For compact records the engine borrows bytes from a 256 KiB window.
An exceptional row, such as an escaped string, switches the rest of the
array to the general decoder one record at a time. Memory then depends on
the largest record and the sizes of exact integers. The row limit does
not limit input bytes. Bee checks syntax through the end of the array
before reporting a schema violation or a failed assertion.

The [registered study](../../experiments/stream-ledger/PLAN.md) uses a
separate journal that checks signs and the overall balance. This example
adds individual control amounts to catch errors that cancel out.
