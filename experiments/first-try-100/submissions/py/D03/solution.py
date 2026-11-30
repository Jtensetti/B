from __future__ import annotations

import posixpath


def main() -> None:
    print(posixpath.join("/var/log", "app.log"))
    _, ext = posixpath.splitext("report.tar.gz")
    print(ext)


if __name__ == "__main__":
    main()
