from __future__ import annotations


def compute_tariff_cents(n: int) -> int:
    return n * 200


def tariff(n: int) -> int:
    return compute_tariff_cents(n) // 100


def main() -> None:
    print(tariff(7))


if __name__ == "__main__":
    main()
