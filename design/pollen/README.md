# Bee Pollen 🐝

Bee Pollen is the design language for Bee for interfaces. It borrows Material 3's
idea of semantic colour roles, clear hierarchy and inset surfaces, not Google's
exact palette or components. Its larger, brighter blocks are reserved for a
specific reason: an action, a state or the one place a person should look next.

## Foundations

Role | Fill | Foreground | Use
--- | --- | --- | ---
Day surface | #FEFAF6 | #21182F | Quiet light canvas
Night surface | #191523 | #F8F1FF | Quiet dark canvas
Iris | #5623AA | #FFFFFF | Primary action or selected state
Honey | #FFCA42 | #21182F | Attention worth calling out, not an error by itself
Clover | #6EE5BE | #21182F | Ready or success
Rosette | #FF9DB9 | #21182F | Needs review, always with a text label

- Keep the surface neutral. Use one high-emphasis accent per region; the
  palette gallery is deliberately a specimen sheet, not a model dashboard.
- Use the named type styles for display, headings, titles, labels and body, not
  size by eye. Paragraphs inherit 1 rem. The system uses the local font stack.
- Space in 8 px steps: 8 for related labels, 16 for controls, 24 for sections,
  32 between major groups. Controls are 48 px high with a 16 px radius; panels
  use a 24 px radius. Keep pills for compact statuses.
- Pair every coloured state with text, and keep native control labels and focus
  indicators. Use both text and shape to communicate what's clickable.
- The demo adds no scripted animation. Motion must not carry meaning on its own.

## Generate a standalone reference with Bee

From the repository root, use a self-hosted `bee` executable with
0.39-preview support. This builds and runs a reusable Pollen compiler Hive.
The explicit edition overrides the gallery's local 0.38 project file.
The reference needs no Python, JavaScript, web server, network or fonts
beyond those already on the device.

```sh
(
  set -eu
  work=$(mktemp -d)
  bee build design/pollen/compiler.bee --edition 0.39-preview --target hive -o "$work/pollen.hive"
  {
    printf 'render html\n'
    cat design/pollen/theme.pollen
  } | bee run "$work/pollen.hive" > "$work/reference.html"
  if ! grep -q '^<!doctype html>' "$work/reference.html"
  then
    cat "$work/reference.html" >&2
    exit 1
  fi
  printf 'Open %s/reference.html\n' "$work"
)
```

Prefix the input with `render html` on its own first line to select HTML.
An optional title follows on the same line, for example
`render html Autumn & winter`. Words are joined with single spaces and
escaped as text. The directive is outside the numbered theme source.
Without the directive, the compiler emits Bee declarations.

Open the page locally. Palette entries include the RGB values. Scale bars
show declared sizes up to the available width. Each role has a specimen,
a link to its parent where applicable and an expandable list of resolved
properties with token names. Colour alone carries no required information.
A specimen with only one colour gets a black or white counterpart. This
preview choice leaves the actual declarations unchanged. Samples use a
fixed container and generic text, so layout can differ in an application.
The reference is static. The interactive gallery below remains a separate
hosted web application.

To check a specific frozen compiler independently of the checkout's
bootstrap source, run the three native reference tests with an absolute
executable path. Only the test driver needs Python for this check.

```sh
POLLEN_BEE=/absolute/path/to/bee python -m pytest -q tests/test_pollen_compiler.py -k native_reference
```

## Write a theme in Pollen

[theme.pollen](theme.pollen) defines the gallery's 19 tokens and 31 roles.
[compiler.bee](compiler.bee) reads UTF-8 Pollen on stdin and emits Bee 0.38
colour, length and style declarations. It runs on the Bee VM and can be
compiled by the [Bee bootstrap compiler](../../bootstrap/README.md).

```text
pollen 1
require Day Night
color ink #21182F
color paper #FEFAF6
length inset 16px
role Day bg=paper color=ink padding=inset size=1rem
role Night extends Day bg=ink color=paper
```

The version and role contract are the first two nonblank lines. Every
required role must exist. Extra roles can serve as parents. Each declaration
takes one line. Blank lines, spaces, tabs and CRLF are accepted. Use
`key=value` without spaces around the equals sign. Tokens and parents must
precede their uses. Pollen rejects duplicate names and repeated properties.
There are no quoted strings, raw Bee expressions, imports or comments.

- Use lower-case ASCII letters, digits and underscores for token names,
  starting with a letter. Start role names with an upper-case ASCII letter.
  Subsequent characters may also be lower-case. Avoid Bee keywords and types.
- Use `color` for six-digit RGB and `length` for nonnegative measures in
  `px`, `rem`, `pct`, `vw` or `vh`. Colour and length properties take a
  literal or a token of the same kind. Font size must be positive.
- Numbers allow one to six digits on each side of an optional decimal
  point. Omit leading zeros except the single zero in `0` or `0.5`.
  Use a positive integer for `columns`, a duration such as `120ms` for
  `transition`, and a number from 0 to 1 for `opacity`.
- All 29 [web style properties](../../b_lang/web_types.py) are available.
  Use bare choices such as `weight=bold`, `justify=between` and
  `align=center`. The compiler lists allowed values for a rejected choice.
  Pollen 1 restricts margins to nonnegative lengths.

When a role has both `bg` and `color`, Pollen resolves inherited values
and requires a contrast ratio of 4.5 to 1, or 3 to 1 for large text.
Large text starts at 24 px, or 18.66 px for bold or semibold, using
16 px per rem. The native compiler uses integer arithmetic. Its 16 rows
of 16 sRGB channel values follow the web checker's linearisation formula,
rounded to billionths. Decisions on a threshold may differ from floating
point. Keep the final strict web build. Neither check sees every rendered
combination, including opacity, overlays and colours supplied by a container.

### Rebuild the gallery from source

Run this shell example at the repository root with `bvm` and the hosted
`b` CLI installed. The compiler source uses 0.39-preview explicitly because
the gallery's local project file selects 0.38. The first command that builds
a Hive uses the native seed. The two subsequent compilation steps run Bee
programs. A successful Pollen response starts with `let` or `style`.
A rejected input produces one JSON object with `error`, one-based `line`
and `detail`, with no partial output. As with the bootstrap compiler, a
diagnostic is a successful process response.

```sh
(
  set -eu
  work=$(mktemp -d)
  pollen=design/pollen
  bvm build bootstrap/compiler.bee --edition 0.39-preview --target hive -o "$work/compiler.hive"
  bvm run "$work/compiler.hive" < "$pollen/compiler.bee" > "$work/pollen.comb"
  bvm check "$work/pollen.comb"
  bvm run "$work/pollen.comb" < "$pollen/theme.pollen" > "$work/styles.bee"
  if ! grep -Eq '^(let|style) ' "$work/styles.bee"
  then
    cat "$work/styles.bee" >&2
    exit 1
  fi
  cp "$pollen/gallery.bee" "$pollen/b.toml" "$work/"
  {
    cat "$work/styles.bee"
    printf '\n'
    sed -n '/^view /,$p' "$pollen/theme.bee"
  } > "$work/theme.bee"
  b build "$work/gallery.bee" --strict --target web -o "$work/pollen.html"
  printf 'Gallery in %s/pollen.html\n' "$work"
)
```

The three views at the end of [theme.bee](theme.bee) are hand-written Bee.
The example appends those views to the generated declarations in a fresh
directory. The default result matches the checked-in module byte for byte
with LF line endings. Another app can import the generated declarations
alone. Changing a palette does not rewrite literal labels in the gallery.
View composition and interaction in the gallery still use Bee's hosted
web toolchain. This compiler targets small trusted themes. Name resolution
scans prior declarations and inheritance uses recursion.

Run `python -m pytest -q tests/test_pollen_compiler.py tests/test_pollen_gallery.py`
with `BVM`, a `bvm` on PATH or Go available. The tests compare the native
seed and bootstrap Comb bytes, compile the unchanged gallery, rebuild it
with different colours and spacing, and check a separate program using
every property. They also exercise rejection diagnostics and inherited
contrast against the hosted calculation.

## Use Bee Pollen

The reusable role tokens and style/component definitions live in **theme.bee**.
The **gallery.bee** application imports that module and pins Bee 0.38 with
the local b.toml file. Import the theme module into another Bee 0.38 web program
and use semantic styles such as Day, Panel, Action and Field, rather than
copying hex codes. For an example, render a card with the Panel style and use
the state_label view with a named state colour.

Build the standalone HTML from the root of the repo:

    b build design/pollen/gallery.bee --strict --target web -o pollen.html

Open pollen.html and try **Appearance** and **Specimen status**. It works
without npm, React, web fonts or network access. The strict build checks
declared foreground/background contrast; that is a guardrail, not a claim of
full WCAG conformance.

References: [Material 3 colour roles](https://m3.material.io/styles/color/the-color-system),
[Google's Expressive design research](https://design.google/library/expressive-material-design-google-research),
[WCAG 2.2 contrast minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html).

## Verify the gallery

After building, run the browser smoke test with Playwright:

    python design/pollen/test_gallery.py pollen.html --chromium /path/to/chromium

The smoke test checks 1440, 390 and 320 px layouts, keyboard focus, both
appearance modes, all four status colours, 48 px controls and zero external
requests. The six default text/fill pairs range from 8.72:1 to 16.35:1.
