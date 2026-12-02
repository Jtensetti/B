# Bee 0.38 🐝: source, BIR, and Backpack

Bee source files use .bee. New projects select edition 0.38 by putting
edition = "0.38" under [language] in b.toml. You can also use --edition 0.38. The edition replaces the public names of the
core functions, rather than adding duplicate spellings. The build and run
commands stay ordinary.

    b run examples/bee038/round.bee
    b build examples/bee038/round.bee --target bir -o round.bir
    b build examples/bee038/round.bee --target backpack
    bvm run examples/bee038/round.backpack

- **Bee** (.bee): source code. For local imports give the actual filename,
  e.g. import "shared.bee" as shared.
- **BIR** (.bir): the checked intermediate representation. Run it
  with bvm round.bir, or print it with b bir examples/bee038/round.bee.
- **Backpack** (.backpack): a sealed delivery. It is an archive, not the
  intermediate representation. Inspect it with bvm inspect and check its
  contents with bvm verify.
- **Beehive** (.beehive.json): an editable upgrade capsule created by
  b seal. Run with b run or replace a dependency with b upgrade.

The [complete core vocabulary](../b_lang/nativevm/source-words.json) maps the
new spelling to its original operation. For example, tally(xs) counts
elements, total(xs) adds them, pick_high(a, b) selects the larger value,
and stitch(words, ", ") joins fragments of text. Ordinary syntax such as
print, let and fn is unchanged.

Existing wire identifiers are unchanged: BIR still reads and writes the
original bir schema, and Backpack still uses the original bpack wire
format. Frozen source editions and archived experiment inputs keep their
original vocabulary. The new names do not change which operations are
available on standalone and hosted backends.
