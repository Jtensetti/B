from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class SEK:
    amount: Decimal

    @classmethod
    def from_str(cls, value: str) -> SEK:
        return cls(Decimal(value))

    def format_amount(self) -> str:
        normalized = self.amount.normalize()
        text = format(normalized, "f")
        return f"{text}.0" if "." not in text else text


def add_sek(a: SEK, b: SEK) -> SEK:
    return SEK(a.amount + b.amount)


def main() -> None:
    print(add_sek(SEK.from_str("0.1"), SEK.from_str("0.2")).format_amount())
    print(add_sek(SEK.from_str("19.95"), SEK.from_str("0.05")).format_amount())


if __name__ == "__main__":
    main()
