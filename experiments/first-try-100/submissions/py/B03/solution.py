from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class USD:
    amount: Decimal


@dataclass(frozen=True)
class SEK:
    amount: Decimal

    def format_amount(self) -> str:
        normalized = self.amount.normalize()
        text = format(normalized, "f")
        return f"{text}.0" if "." not in text else text


@dataclass(frozen=True)
class SekPerUsd:
    rate: Decimal


def to_sek(usd: USD, fx_rate: SekPerUsd) -> SEK:
    return SEK(usd.amount * fx_rate.rate)


def main() -> None:
    converted = to_sek(USD(Decimal("25")), SekPerUsd(Decimal("10.4")))
    print(converted.format_amount())


if __name__ == "__main__":
    main()
