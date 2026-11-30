from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Celsius:
    value: float


@dataclass(frozen=True)
class Fahrenheit:
    value: float


def to_fahrenheit(temp: Celsius) -> Fahrenheit:
    return Fahrenheit(temp.value * 9.0 / 5.0 + 32.0)


def main() -> None:
    for deg_c in (0.0, 20.0, 100.0):
        print(to_fahrenheit(Celsius(deg_c)).value)


if __name__ == "__main__":
    main()
