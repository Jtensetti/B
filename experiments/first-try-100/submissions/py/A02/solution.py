from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reading:
    site: str
    temp: int
    ok: bool


def summarize(readings: list[Reading]) -> tuple[int, int, int, int]:
    total = 0
    ok_count = 0
    ok_sum = 0
    peak: int | None = None

    for reading in readings:
        total += 1
        if reading.ok:
            ok_count += 1
            ok_sum += reading.temp
        if peak is None or reading.temp > peak:
            peak = reading.temp

    return total, ok_count, ok_sum, 0 if peak is None else peak


def main() -> None:
    readings: list[Reading] = [
        Reading("N", 18, True),
        Reading("S", 24, True),
        Reading("E", 31, False),
        Reading("W", 15, True),
    ]
    total, ok_count, ok_sum, peak = summarize(readings)
    print(total)
    print(ok_count)
    print(ok_sum)
    print(peak)


if __name__ == "__main__":
    main()
