# Bee 0.38 🐝: source, Comb, and Hive

Bee source files use .bee. New projects select edition 0.38 by putting
edition = "0.38" under [language] in b.toml. You can also use --edition 0.38.
See the [capability and portability limits](bee-capabilities.md).
The edition replaces the public names of core functions, rather than adding
duplicate spellings. The build and run
commands stay ordinary.

    b run examples/bee038/round.bee
    b build examples/bee038/round.bee --target comb -o round.comb
    b build examples/bee038/round.bee --target hive
    bvm run examples/bee038/round.hive

- **Bee** (.bee): source code. For local imports give the actual filename,
  e.g. import "shared.bee" as shared.
- **Comb** (.comb): the checked intermediate representation. Run it
  with bvm round.comb, or print it with b comb examples/bee038/round.bee.
- **Hive** (.hive): a sealed delivery. It is an archive, not the
  intermediate representation. Inspect it with bvm inspect and check its
  contents with bvm verify.
- **Cell** (.cell.json): an upgrade capsule created by
  b seal. Run with b run or replace a dependency with b upgrade.

The [complete core vocabulary](../b_lang/nativevm/source-words.json) maps the
new spelling to its original operation. For example, tally(xs) counts
elements, total(xs) adds them, pick_high(a, b) selects the larger value,
and stitch(words, ", ") joins fragments of text. Ordinary syntax such as
print, let and fn is unchanged.

Existing wire identifiers are unchanged: Comb still reads and writes the
original bir schema, and Hive still uses the original bpack wire
format. Frozen source editions and archived experiment inputs keep their
original vocabulary. The new names do not change which operations are
available on standalone and hosted backends.


The usual interactive build, run, and check commands show a small 🐝 status
on standard error, and successful builds and seals finish with 🍯. Program
output stays on standard output. JSON and redirected
commands are not decorated. Set NO_EMOJI or NO_COLOR to turn off the decoration.
