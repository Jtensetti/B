from __future__ import annotations

from dataclasses import dataclass
from typing import NoReturn


@dataclass(frozen=True)
class Draft:
    pass


@dataclass(frozen=True)
class Paid:
    amount: int


@dataclass(frozen=True)
class Shipped:
    code: str


@dataclass(frozen=True)
class Cancelled:
    pass


OrderState = Draft | Paid | Shipped | Cancelled


def _assert_never(value: NoReturn) -> NoReturn:
    raise AssertionError(f"Unhandled state: {value!r}")


def describe(s: OrderState) -> str:
    match s:
        case Draft():
            return "draft"
        case Paid(amount=amount):
            return f"paid:{amount}"
        case Shipped(code=code):
            return f"shipped:{code}"
        case Cancelled():
            return "cancelled"
        case _:
            _assert_never(s)


def main() -> None:
    states: list[OrderState] = [
        Draft(),
        Paid(250),
        Shipped("SE99"),
        Cancelled(),
    ]
    for state in states:
        print(describe(state))


if __name__ == "__main__":
    main()
