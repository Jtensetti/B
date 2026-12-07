"""Frozen Unicode 15 decimal text shared with the standalone engine."""
from functools import cache
import json
import math
from pathlib import Path

_SPACE = "\t\n\v\f\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"


_FROZEN_ZEROES = ()
MAX_FIXED_PLACES = 4096


@cache
def _decimal_translation() -> dict[int, str]:
    zeroes = _FROZEN_ZEROES or json.loads(
        Path(__file__).with_name("nativevm").joinpath("decimal_zeroes.json").read_bytes()
    )
    return {start + offset: str(offset) for start in zeroes for offset in range(10)}


def b_preview_to_float(value) -> float:
    if isinstance(value, str):
        value = value.strip(_SPACE)
        if not value.isascii():
            value = value.translate(_decimal_translation())
            if not value.isascii():
                raise ValueError("Invalid Float text")
    parsed = float(value)
    if not math.isfinite(parsed):
        from .runtime import BBoundaryError

        raise BBoundaryError("Non-finite Float is forbidden")
    return parsed


def b_preview_to_fixed(value, decimals: int) -> str:
    from .runtime import BBoundaryError, b_to_fixed

    if type(decimals) is not int or not 0 <= decimals <= MAX_FIXED_PLACES:
        raise BBoundaryError(f"show_decimals decimals must be between 0 and {MAX_FIXED_PLACES}")
    return b_to_fixed(value, decimals)
