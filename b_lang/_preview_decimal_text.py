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


def b_preview_to_int(value) -> int:
    from .runtime import BBoundaryError, b_to_int

    if not isinstance(value, str):
        return b_to_int(value)
    value = value.strip(_SPACE)
    digits = value[1:] if value.startswith(("+", "-")) else value
    if not (digits.isascii() and digits.isdecimal()):
        raise BBoundaryError("Invalid Int text")
    return int(value)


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

def js_decimal_text(zeroes) -> bytes:
    # Generate from the same tables as the hosted and standalone readers.
    # JavaScript trim() differs on NEL and BOM, and Unicode regexp tables
    # depend on the browser version.
    header = ("const _b_decimal_spaces = " + json.dumps(_SPACE) + ";\n"
              "const _b_decimal_zeroes = " + json.dumps(zeroes) + ";\n")
    return (header + r"""
function _b_trim_numeric_text(text) {
  let first = 0, last = text.length;
  while (first < last && _b_decimal_spaces.includes(text[first])) first++;
  while (last > first && _b_decimal_spaces.includes(text[last - 1])) last--;
  return text.slice(first, last);
}
function _b_normalize_decimal(text) {
  const trimmed = _b_trim_numeric_text(text);
  if (!/[^\x00-\x7f]/.test(trimmed)) return trimmed;
  let normalized = "";
  for (const ch of trimmed) {
    const code = ch.codePointAt(0);
    const zero = code >= 128 && _b_decimal_zeroes.find(z => z <= code && code < z + 10);
    normalized += zero ? String.fromCharCode(48 + code - zero) : ch;
  }
  return normalized;
}
""").encode("ascii")


JS_FIXED_FORMAT = r"""
function _b_b_to_fixed(value, places) {
    if (!Number.isSafeInteger(places) || places < 0 || places > 4096) {
        throw new RangeError("show_decimals decimals must be between 0 and 4096");
    }
    const n = Number(value);
    if (!Number.isFinite(n)) throw new RangeError("nonfinite Float");
    const bits = new DataView(new ArrayBuffer(8));
    bits.setFloat64(0, n, false);
    const word = bits.getBigUint64(0, false);
    const exponent = Number(word >> 52n & 0x7ffn);
    const fraction = word & 0xfffffffffffffn;
    const mantissa = exponent === 0 ? fraction : fraction + (1n << 52n);
    const powerOfTwo = places + (exponent === 0 ? -1074 : exponent - 1075);
    // Decimal scaling is exact; only the final binary division rounds.
    let scaled = mantissa * 5n ** BigInt(places);
    if (powerOfTwo >= 0) {
        scaled <<= BigInt(powerOfTwo);
    } else {
        const shift = BigInt(-powerOfTwo);
        const integer = scaled >> shift;
        const remainder = scaled - (integer << shift);
        const half = 1n << (shift - 1n);
        scaled = integer + ((remainder > half || (remainder === half && (integer & 1n) !== 0n)) ? 1n : 0n);
    }
    const text = scaled.toString().padStart(places + 1, "0");
    const result = places === 0 ? text : text.slice(0, -places) + "." + text.slice(-places);
    return (word >> 63n ? "-" : "") + result;
}
"""


def b_round_away_preview(value) -> int:
    from .runtime import BBoundaryError

    if type(value) is int:
        return value
    f = float(value)
    if not math.isfinite(f):
        raise BBoundaryError("Non-finite Float cannot be rounded")
    whole = math.trunc(f)
    # Adding 0.5 first rounds one extra time, which can move the input
    # across a tie or turn an already integral Float into its neighbour.
    if abs(f - whole) >= 0.5:
        return whole + (1 if f >= 0 else -1)
    return whole


def b_round_even_preview(value) -> int:
    if type(value) is int:
        return value
    from .runtime import b_round_even

    return b_round_even(value)
