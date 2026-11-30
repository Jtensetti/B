from __future__ import annotations


def spikes(xs: list[int]) -> int:
    return sum(1 for a, b in zip(xs, xs[1:]) if b - a >= 5)


def main() -> None:
    print(spikes([10, 12, 18, 25, 24, 30]))
    print(spikes([5, 5, 5]))


if __name__ == "__main__":
    main()
