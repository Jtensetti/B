from __future__ import annotations


def tier(days: int) -> str:
    if days < 0:
        return "late"
    if days == 0:
        return "same-day"
    if days <= 2:
        return "express"
    if days <= 5:
        return "standard"
    return "economy"


def main() -> None:
    for days in (-1, 0, 2, 5, 9):
        print(tier(days))


if __name__ == "__main__":
    main()
