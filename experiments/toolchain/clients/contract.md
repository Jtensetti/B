# Three first drafts, held apart from compiler development

Measure three new first submissions from one separate AI context per
language. Both writers have the same model family. The Bee writer can
consult the bootstrap guide, quote and three Bee 0.38 examples. The
Python writer uses its prior knowledge of the standard library. The
writers receive the same input and output contracts, cannot see the
evaluation cases and receive no compiler feedback. Compare parsed JSON
including scalar types. Keep failures even when subsequent repairs work.
Do not score individual input rows as independent writing attempts.

* Ledger reads records with a text account, integer amount and Boolean
  posted flag. Return an array with the sum of strictly positive posted
  amounts, number posted and number unposted.
* Route maps negative day counts to overdue, zero to now, one through
  three to soon and the rest to later.
* Quota reads nonnegative integers used and limit. Return the excess for
  each record, floored at zero.

All inputs and outputs are single JSON arrays over standard streams.
The first submissions are immutable. Test each on empty input, an explicit
boundary sample and 12 seeded arrays with separately computed answers.
Reject errors, extra output and timeouts. Record full UTF-8 bytes separately
from correctness. No claim about total AI tokens, price or human effort can
follow from source length. This is a small diagnostic exercise by the same
system that developed the compiler. It does not replace an independent
multi-repository study with multiple models.
