# Bee Syntax (Jtensetti/B)

Syntax highlighting for the Bee language in [Jtensetti/B](https://github.com/Jtensetti/B).

When two installed VS Code extensions both recognize .bee files, use
**Change Language Mode** and select **Bee (Jtensetti/B)**. To make that choice
for the whole workspace, add this association in .vscode/settings.json:

    {
      "files.associations": {
        "*.bee": "b-language"
      }
    }

The stable language ID remains b-language. The TextMate grammar has its own
scope, source.bee.jtensetti, so it can be loaded alongside an unrelated
source.bee grammar. No change to source files or to Hive archives is needed.
