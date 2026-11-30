from __future__ import annotations

import statistics


def main() -> None:
    xs: list[float] = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]
    print(statistics.mean(xs))
    print(statistics.pstdev(xs))


if __name__ == "__main__":
    main()
