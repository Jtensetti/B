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
