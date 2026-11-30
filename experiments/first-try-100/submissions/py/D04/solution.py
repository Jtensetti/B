from __future__ import annotations

import html
import urllib.parse


def main() -> None:
    print(html.escape("<b>B</b>"))
    print(urllib.parse.quote("a b"))


if __name__ == "__main__":
    main()
