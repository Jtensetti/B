from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class USD:
    amount: Decimal

    @classmethod
    def from_str(cls, value: str) -> USD:
        return cls(Decimal(value))

    def format_amount(self) -> str:
        normalized = self.amount.normalize()
        text = format(normalized, "f")
        return f"{text}.0" if "." not in text else text


def line_total(unit_price: USD, qty: int) -> USD:
    return USD(unit_price.amount * qty)


def main() -> None:
    print(line_total(USD.from_str("19.99"), 3).format_amount())
    print(line_total(USD.from_str("0.15"), 7).format_amount())


if __name__ == "__main__":
    main()
