"""Locale-independent casing using the same tables as the standalone engine."""
from functools import lru_cache
import json


_CASE_DATA = ""


@lru_cache(maxsize=1)
def _tables():
    data = json.loads(_CASE_DATA)
    upper = {ord(c): v for c, v in data["upper"].items()}
    lower = {ord(c): v for c, v in data["lower"].items()}
    return upper, lower, data["cased"], data["ignorable"]


def _in_ranges(c, ranges):
    lo, hi = 0, len(ranges)
    while lo < hi:
        mid = (lo + hi) // 2
        if ranges[mid][1] < c:
            lo = mid + 1
        else:
            hi = mid
    return lo < len(ranges) and ranges[lo][0] <= c


def b_frozen_upper(s):
    return s.translate(_tables()[0])


def b_frozen_lower(s):
    _, lower, cased, ignorable = _tables()
    if "Σ" not in s:
        return s.translate(lower)
    out = []
    previous_cased = False
    for i, char in enumerate(s):
        cp = ord(char)
        mapped = lower.get(cp, char)
        if char == "Σ" and previous_cased:
            j = i + 1
            while j < len(s) and _in_ranges(ord(s[j]), ignorable):
                j += 1
            if j == len(s) or not _in_ranges(ord(s[j]), cased):
                mapped = "ς"
        out.append(mapped)
        if not _in_ranges(cp, ignorable):
            previous_cased = _in_ranges(cp, cased)
    return "".join(out)


JS_CASE = """\
function _b_case_contains(cp, ranges) {
  let lo = 0, hi = ranges.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (ranges[mid][1] < cp) lo = mid + 1;
    else hi = mid;
  }
  return lo < ranges.length && ranges[lo][0] <= cp;
}
function _b_frozen_case(s, upper) {
  const data = _b_casing_data;
  const table = upper ? data.upper : data.lower;
  let out = '';
  if (upper || !s.includes('Σ')) {
    for (const char of s) out += table[char] ?? char;
    return out;
  }
  const chars = Array.from(s);
  let previousCased = false;
  for (let i = 0; i < chars.length; ++i) {
    const char = chars[i], cp = char.codePointAt(0);
    let mapped = table[char] ?? char;
    if (char === 'Σ' && previousCased) {
      let j = i + 1;
      while (j < chars.length && _b_case_contains(chars[j].codePointAt(0), data.ignorable)) ++j;
      if (j === chars.length || !_b_case_contains(chars[j].codePointAt(0), data.cased)) mapped = 'ς';
    }
    out += mapped;
    if (!_b_case_contains(cp, data.ignorable)) previousCased = _b_case_contains(cp, data.cased);
  }
  return out;
}
"""


def add_js_case(lines):
    # The first lines are static helpers, which always declare the wrappers.
    if not any("_b_b_str_lower(" in line or "_b_b_str_upper(" in line for line in lines[2:]):
        return
    lines.insert(2, "const _b_casing_data = " + _CASE_DATA + ";\n" + JS_CASE)
