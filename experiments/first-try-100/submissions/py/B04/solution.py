from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Length:
    kilometers: float

    @classmethod
    def km(cls, value: float) -> Length:
        return cls(value)


@dataclass(frozen=True)
class Duration:
    hours: float

    @classmethod
    def minutes(cls, value: float) -> Duration:
        return cls(value / 60.0)


def avg_speed(d: Length, t: Duration) -> float:
    return d.kilometers / t.hours


def main() -> None:
    print(avg_speed(Length.km(90.0), Duration.minutes(90.0)))


if __name__ == "__main__":
    main()
