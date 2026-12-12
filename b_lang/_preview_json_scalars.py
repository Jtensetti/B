"""Preserve Unicode scalar text at the Preview JSON boundary."""
from __future__ import annotations

import json
import re


_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|[\s\S])")
_ERROR = "Invalid JSON input: unpaired Unicode surrogate"


def _paired_escapes(text: str) -> bool:
    pending = None
    for escape in _ESCAPE.finditer(text):
        code = int(escape[1], 16) if escape[1] else 0
        if pending is not None:
            if escape.start() != pending or not 0xDC00 <= code <= 0xDFFF:
                return False
            pending = None
        elif 0xD800 <= code <= 0xDBFF:
            pending = escape.end()
        elif 0xDC00 <= code <= 0xDFFF:
            return False
    return pending is None


def b_preview_from_json(text, btype, records=None):
    from .runtime import BBoundaryError, preview_guard

    if r"\u" in text and not _paired_escapes(text):
        raise BBoundaryError(_ERROR)

    def reject_constant(token):
        # Python accepts these non-JSON spellings unless explicitly disabled.
        raise BBoundaryError(f"Invalid JSON input: non-standard numeric token {token}")

    try:
        parsed = json.loads(text, parse_constant=reject_constant)
    except json.JSONDecodeError as error:
        raise BBoundaryError(f"Invalid JSON input: {error.msg}") from error
    return preview_guard(parsed, btype, records)


# This string is inserted into the staged JS and Web readers. The bytes are
# escaped for their Python runtime-string literal, not for generated JS.
JS_JSON_SCALARS = br"""// JSON.parse merges 1 and 1.0 into the same Number. Keep integral
// Float tokens distinct through the recursive type guard even in browsers
// without JSON.parse source access. No wrapper escapes into user code.
class _b_json_float {
  constructor(value) { this.value = value; }
}
function _b_json_unwrap(value) {
  if (value instanceof _b_json_float) return value.value;
  if (value && typeof value === 'object') {
    const list = Array.isArray(value);
    for (const key of _b_keys(value)) {
      if (value[key] instanceof _b_json_float) {
        if (!_b_shapes.has(value)) _b_shapes.set(value, new Map());
        _b_shapes.get(value).set(list ? Number(key) : key, ['Float']);
      }
      value[key] = _b_json_unwrap(value[key]);
    }
  }
  return value;
}
function _b_json_pair(text) {
  // Root scalar values have no owning object on which to keep a shape.
  const value = _b_guard(_b_b_from_json(text), ['Any']);
  const kind = value instanceof _b_json_float ? 'Float' : 'Any';
  return [_b_json_unwrap(value), [kind]];
}
function _b_ordered_json(text, number) {
  // Prefix every actual key, including escaped ones, to preserve insertion
  // order. The empty key is now reserved for synthetic numeric tokens.
  const tokens = /"(?:[^"\\\\]|\\\\.)*"(\\s*:)?|-?(?:0|[1-9][0-9]*)(?:[.][0-9]+)?(?:[eE][+-]?[0-9]+)?/g;
  const keyed = text.replace(tokens, (token, colon) => {
    if (token[0] === '"') return colon ? '"_' + token.slice(1) : token;
    // Integer zero has no sign, unlike -0.0 and -0e0.
    if (token === '-0') return '0';
    if (!number && /[.eE]/.test(token) && Number.isInteger(Number(token))) return '{"":' + token + '}';
    return token;
  });
  return JSON.parse(keyed, (_key, value, context) => {
    if (typeof value === 'number' && number) return number(value, context);
    if (!value || Array.isArray(value) || typeof value !== 'object') return value;
    if (Object.hasOwn(value, '')) return new _b_json_float(value['']);
    return _b_dict(Object.entries(value).map(([k, v]) => [k.slice(1), v]));
  });
}
function _b_b_from_json(text) {
  if (text.includes('\\\\u')) {
    let pending = -1;
    const invalid = () => { throw new Error('Invalid JSON input: unpaired Unicode surrogate'); };
    for (const escape of text.matchAll(/\\\\(?:u([0-9a-fA-F]{4})|[\\s\\S])/g)) {
      const code = escape[1] ? parseInt(escape[1], 16) : 0;
      if (pending !== -1) {
        if (escape.index !== pending || code < 0xDC00 || code > 0xDFFF) invalid();
        pending = -1;
      } else if (code >= 0xD800 && code <= 0xDBFF) {
        pending = escape.index + escape[0].length;
      } else if (code >= 0xDC00 && code <= 0xDFFF) {
        invalid();
      }
    }
    if (pending !== -1) invalid();
  }
  const decoded = _b_ordered_json(text);
  // A dynamic Any value has no Int guard. Do not silently round an integer
  // token (including a nested one) before Bee sees it.
  if (/[0-9]{16}/.test(text)) {
    const tokens = /"(?:[^"\\\\]|\\\\.)*"|-?(?:0|[1-9][0-9]*)(?:[.][0-9]+)?(?:[eE][+-]?[0-9]+)?/g;
    for (const match of text.matchAll(tokens)) {
      const token = match[0];
      if (token[0] === '"' || /[.eE]/.test(token)) continue;
      const number = Number(token);
      if (!Number.isSafeInteger(number) && (!Number.isFinite(number) || BigInt(number) !== BigInt(token))) {
        throw new Error('Invalid JSON input: integer cannot be represented exactly in JS');
      }
    }
  }
  return decoded;
}"""
