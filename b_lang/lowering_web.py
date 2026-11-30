"""Independent Web (HTML + CSS + JS) lowering backend consuming checked BIR.

Compiles B 0.21 programs (with enums, match, records, units/currencies, cases,
summarize, history_count, styles, reactive state, actions, declarative views,
and SVG visualizations) into a single, zero-dependency, self-contained HTML file.
"""
from __future__ import annotations

import html
import json
import keyword
from typing import Any

from .ir import ExprIR, ProgramIR, StyleDef
from .lowering_js import _JS_RESERVED, _JS_TEXT_NUMBERS, JavaScriptLowerer, _js_name
from .types import BError


_BASE_CSS = """\
*, *::before, *::after { box-sizing: border-box; }
html, body { margin: 0; padding: 0; font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; line-height: 1.5; -webkit-font-smoothing: antialiased; }
.b-page { min-height: 100vh; padding: 24px; background: #ffffff; color: #0f172a; }
.b-header, .b-main, .b-section, .b-box { display: flex; flex-direction: column; gap: 12px; }
.b-row { display: flex; flex-direction: row; align-items: center; gap: 12px; flex-wrap: wrap; }
.b-col { display: flex; flex-direction: column; gap: 12px; }
.b-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; }
.b-card { display: flex; flex-direction: column; gap: 10px; padding: 16px; border-radius: 12px; border: 1px solid rgba(148, 163, 184, 0.28); }
.b-heading { margin: 0; line-height: 1.25; }
.b-text { margin: 0; }
.b-badge { display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 13px; font-weight: 600; width: fit-content; }
.b-metric { display: flex; flex-direction: column; gap: 4px; padding: 14px 16px; border-radius: 10px; border: 1px solid rgba(148, 163, 184, 0.28); }
.b-metric-label { font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; opacity: 0.82; }
.b-metric-value { font-size: 24px; font-weight: 700; }
.b-divider { border: 0; border-top: 1px solid rgba(148, 163, 184, 0.35); margin: 4px 0; width: 100%; }
.b-btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 8px 14px; border-radius: 8px; border: 1px solid rgba(148, 163, 184, 0.4); font: inherit; font-weight: 600; cursor: pointer; background: #1e293b; color: #f8fafc; transition: opacity 120ms ease, transform 80ms ease; }
.b-btn:hover:not(:disabled) { opacity: 0.92; }
.b-btn:active:not(:disabled) { transform: translateY(1px); }
.b-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.b-btn:focus-visible, .b-input:focus-visible, .b-select:focus-visible { outline: 2px solid #38bdf8; outline-offset: 2px; }
.b-field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; font-weight: 600; }
.b-input, .b-select { font: inherit; font-weight: 400; padding: 8px 10px; border-radius: 8px; border: 1px solid rgba(148, 163, 184, 0.45); background: #ffffff; color: #0f172a; min-width: 140px; }
.b-toggle { display: inline-flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 500; cursor: pointer; user-select: none; }
.b-progress-wrap { display: flex; flex-direction: column; gap: 6px; width: 100%; }
.b-progress-head { display: flex; justify-content: space-between; font-size: 13px; font-weight: 600; }
.b-progress-track { width: 100%; height: 12px; border-radius: 999px; background: rgba(148, 163, 184, 0.28); overflow: hidden; }
.b-progress-fill { height: 100%; border-radius: 999px; background: #2563eb; transition: width 160ms ease; }
.b-chart { width: 100%; overflow: visible; }
.b-svg { display: block; max-width: 100%; }
"""

_WEB_RUNTIME_JS = """\
'use strict';
function _b_mod(a, b) { if (b === 0) throw new Error('ZeroDivisionError'); return ((a % b) + b) % b; }
function _b_div(a, b) { if (b === 0) throw new Error('ZeroDivisionError'); return a / b; }
function _b_add(a, b) { if (Array.isArray(a) && Array.isArray(b)) return a.concat(b); return a + b; }
function _b_eq(a, b) {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => _b_eq(v, b[i]));
  if (Array.isArray(a) || Array.isArray(b)) return false;
  const ka = Object.keys(a), kb = Object.keys(b);
  return ka.length === kb.length && ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && _b_eq(a[k], b[k]));
}
function _b_cmp(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) {
    for (let i = 0; i < Math.min(a.length, b.length); i++) { const c = _b_cmp(a[i], b[i]); if (c !== 0) return c; }
    return a.length - b.length;
  }
  return a < b ? -1 : a > b ? 1 : 0;
}
function _b_b_len(x) {
  if (typeof x === 'string') return Array.from(x).length;
  if (Array.isArray(x)) return x.length;
  if (x && typeof x === 'object') return Object.keys(x).length;
  return 0;
}
function _b_b_abs(x) { return Math.abs(x); }
function _b_b_min(a, b) { return a <= b ? a : b; }
function _b_b_max(a, b) { return a >= b ? a : b; }
function _b_b_round_even(x) {
  const f = Math.floor(x), diff = x - f;
  if (diff < 0.5) return f;
  if (diff > 0.5) return f + 1;
  return f % 2 === 0 ? f : f + 1;
}
function _b_b_round_away(x) { return x >= 0 ? Math.floor(x + 0.5) : Math.ceil(x - 0.5); }
function _b_b_div_euclid(a, b) { let q = Math.floor(a / b); if (a - q * b < 0) q += (b < 0 ? 1 : -1); return q; }
function _b_b_rem_euclid(a, b) { return a - _b_b_div_euclid(a, b) * b; }
function _b_b_rem_trunc(a, b) { return a % b === 0 ? 0 : a % b; }
function _b_b_scalar(x) { return x; }
function _b_b_to_text(x) {
  if (x === null) return 'none';
  if (typeof x === 'boolean') return x ? 'true' : 'false';
  return String(x);
}
function _b_b_to_float(x) { return Number(x); }
function _b_b_to_int(x) { return Math.trunc(x); }
function _b_b_to_fixed(x, d) { return Number(x).toFixed(d); }
function _b_b_clamp(x, lo, hi) { return x < lo ? lo : (x > hi ? hi : x); }
function _b_dec_parse(v) {
  const s = String(v).trim();
  if (s.includes('e') || s.includes('E')) return null;
  const neg = s.startsWith('-');
  const body = (neg || s.startsWith('+')) ? s.slice(1) : s;
  const dot = body.indexOf('.');
  const scale = dot < 0 ? 0 : body.length - dot - 1;
  const digits = dot < 0 ? body : body.slice(0, dot) + body.slice(dot + 1);
  return { m: (neg ? -1n : 1n) * BigInt(digits || '0'), s: scale };
}
function _b_dec_op(a, b, op) {
  const pa = _b_dec_parse(a), pb = _b_dec_parse(b);
  if (!pa || !pb) return op === '+' ? a + b : op === '-' ? a - b : a * b;
  let m, scale;
  if (op === '*') { m = pa.m * pb.m; scale = pa.s + pb.s; }
  else {
    scale = Math.max(pa.s, pb.s);
    const ma = pa.m * (10n ** BigInt(scale - pa.s));
    const mb = pb.m * (10n ** BigInt(scale - pb.s));
    m = op === '+' ? ma + mb : ma - mb;
  }
  const neg = m < 0n;
  const digits = (neg ? -m : m).toString().padStart(scale + 1, '0');
  const str = (neg ? '-' : '') + (scale === 0 ? digits : digits.slice(0, -scale) + '.' + digits.slice(-scale));
  return Number(str);
}
function _b_b_money_add(a, b) { return _b_dec_op(a, b, '+'); }
function _b_b_money_sub(a, b) { return _b_dec_op(a, b, '-'); }
function _b_b_money_mul(a, b) { return _b_dec_op(a, b, '*'); }
function _b_b_hex(raw) {
  const s = String(raw).trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(s)) return s;
  if (/^#[0-9a-f]{3}$/.test(s)) return '#' + s[1]+s[1]+s[2]+s[2]+s[3]+s[3];
  throw new Error('Invalid hex color: ' + raw);
}
function _b_b_rgb(r, g, b) {
  const h = (n) => Math.max(0, Math.min(255, Math.trunc(n))).toString(16).padStart(2, '0');
  return '#' + h(r) + h(g) + h(b);
}
function _b_lum(hexStr) {
  const c = _b_b_hex(hexStr);
  const chan = [parseInt(c.slice(1,3),16), parseInt(c.slice(3,5),16), parseInt(c.slice(5,7),16)].map((v) => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2];
}
function _b_b_contrast_ratio(fg, bg) {
  const l1 = _b_lum(fg), l2 = _b_lum(bg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
function _b_b_json_encode(x) { return JSON.stringify(x); }
function _b_b_from_json(text) { return JSON.parse(text); }
function _b_b_str_contains(s, sub) { return s.includes(sub); }
function _b_b_str_starts(s, p) { return s.startsWith(p); }
function _b_b_str_ends(s, p) { return s.endsWith(p); }
function _b_b_str_lower(s) { return s.toLowerCase(); }
function _b_b_str_upper(s) { return s.toUpperCase(); }
function _b_b_str_trim(s) { return s.trim(); }
function _b_b_str_split(s, sep) { return s.split(sep); }
function _b_b_str_join(xs, sep) { return xs.join(sep); }
function _b_b_str_replace(s, oldS, newS) { return s.split(oldS).join(newS); }
function _b_assert(cond, msg) { if (!cond) throw new Error(msg); }
function _b_guard(val, _t) { return val; }
function _b_record_with(rec, updates) { return Object.assign({}, rec, updates); }

const _SVG_NS = 'http://www.w3.org/2000/svg';
let _b_field_seq = 0;

function _b_svg_el(tag, props) {
  return { __svg: true, tag, props };
}

function _b_ui(tag, props, children, extra) {
  return { __ui: true, tag, props: props || {}, children: children || [], extra: extra || {} };
}

function _b_mount_svg(node) {
  const el = document.createElementNS(_SVG_NS, node.tag);
  const p = node.props || {};
  if (node.tag === 'text') {
    el.setAttribute('x', String(p.x));
    el.setAttribute('y', String(p.y));
    el.setAttribute('fill', p.fill);
    if (p.size !== undefined) el.setAttribute('font-size', String(p.size));
    el.textContent = p.text;
    return el;
  }
  for (const [k, v] of Object.entries(p)) {
    const attr = k === 'stroke_width' ? 'stroke-width' : k;
    el.setAttribute(attr, String(v));
  }
  return el;
}

function _b_mount(vnode) {
  if (!vnode || vnode.tag === 'empty') return document.createDocumentFragment();
  if (vnode.tag === 'group') {
    const frag = document.createDocumentFragment();
    for (const c of vnode.children) frag.appendChild(_b_mount(c));
    return frag;
  }
  const p = vnode.props || {};
  const tag = vnode.tag;
  const cls = (base) => p.style ? (base + ' ' + p.style) : base;

  if (tag === 'divider') {
    const hr = document.createElement('hr');
    hr.className = cls('b-divider');
    return hr;
  }
  if (tag === 'page') {
    if (p.title) document.title = p.title;
    const div = document.createElement('div');
    div.className = cls('b-page');
    if (p.id) div.id = p.id;
    for (const c of vnode.children) div.appendChild(_b_mount(c));
    return div;
  }
  if (['header', 'main', 'section', 'box', 'row', 'col', 'grid', 'card'].includes(tag)) {
    const domTag = ['header', 'main', 'section'].includes(tag) ? tag : 'div';
    const el = document.createElement(domTag);
    el.className = cls('b-' + tag);
    if (p.id) el.id = p.id;
    if (p.label) el.setAttribute('aria-label', p.label);
    if (p.on_click) {
      el.setAttribute('role', 'button');
      el.setAttribute('tabindex', '0');
      el.addEventListener('click', () => p.on_click());
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); p.on_click(); } });
    }
    for (const c of vnode.children) el.appendChild(_b_mount(c));
    return el;
  }
  if (tag === 'heading') {
    const lvl = Math.max(1, Math.min(6, Math.trunc(p.level || 1)));
    const h = document.createElement('h' + lvl);
    h.className = cls('b-heading');
    if (p.id) h.id = p.id;
    h.textContent = p.text;
    return h;
  }
  if (tag === 'text') {
    const el = document.createElement('p');
    el.className = cls('b-text');
    if (p.id) el.id = p.id;
    el.textContent = p.text;
    return el;
  }
  if (tag === 'badge') {
    const el = document.createElement('span');
    el.className = cls('b-badge');
    if (p.id) el.id = p.id;
    el.textContent = p.text;
    return el;
  }
  if (tag === 'metric') {
    const el = document.createElement('div');
    el.className = cls('b-metric');
    el.setAttribute('data-metric-label', p.label);
    if (p.id) el.id = p.id;
    const lbl = document.createElement('span');
    lbl.className = 'b-metric-label';
    lbl.textContent = p.label;
    const val = document.createElement('strong');
    val.className = 'b-metric-value';
    val.textContent = p.value;
    el.append(lbl, val);
    return el;
  }
  if (tag === 'button') {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = cls('b-btn');
    if (p.id) btn.id = p.id;
    if (p.disabled) btn.disabled = true;
    btn.textContent = p.text;
    btn.addEventListener('click', () => p.on_click());
    return btn;
  }
  if (tag === 'input' || tag === 'number_input') {
    const key = p.id || ('b-field-' + (++_b_field_seq) + '-' + p.label);
    const wrap = document.createElement('label');
    wrap.className = 'b-field';
    const span = document.createElement('span');
    span.className = 'b-label';
    span.textContent = p.label;
    const inp = document.createElement('input');
    inp.type = tag === 'number_input' ? 'number' : 'text';
    inp.className = cls('b-input');
    inp.setAttribute('aria-label', p.label);
    inp.setAttribute('data-b-key', key);
    if (p.id) inp.id = p.id;
    if (p.placeholder) inp.placeholder = p.placeholder;
    if (p.min !== undefined) inp.min = String(p.min);
    if (p.max !== undefined) inp.max = String(p.max);
    if (p.step !== undefined) inp.step = String(p.step);
    inp.value = String(p.value);
    inp.addEventListener('input', (e) => {
      if (tag === 'number_input') {
        const raw = e.target.value;
        const parsed = vnode.extra.is_int ? parseInt(raw, 10) : parseFloat(raw);
        if (Number.isFinite(parsed)) p.on_input(parsed);
      } else {
        p.on_input(e.target.value);
      }
    });
    wrap.append(span, inp);
    return wrap;
  }
  if (tag === 'select') {
    const key = p.id || ('b-select-' + (++_b_field_seq) + '-' + p.label);
    const wrap = document.createElement('label');
    wrap.className = 'b-field';
    const span = document.createElement('span');
    span.className = 'b-label';
    span.textContent = p.label;
    const sel = document.createElement('select');
    sel.className = cls('b-select');
    sel.setAttribute('aria-label', p.label);
    sel.setAttribute('data-b-key', key);
    if (p.id) sel.id = p.id;
    for (const optText of (p.options || [])) {
      const opt = document.createElement('option');
      opt.value = optText;
      opt.textContent = optText;
      if (optText === p.value) opt.selected = true;
      sel.appendChild(opt);
    }
    sel.addEventListener('change', (e) => p.on_change(e.target.value));
    wrap.append(span, sel);
    return wrap;
  }
  if (tag === 'toggle') {
    const wrap = document.createElement('label');
    wrap.className = cls('b-toggle');
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = Boolean(p.checked);
    cb.setAttribute('aria-label', p.label);
    if (p.id) cb.id = p.id;
    cb.addEventListener('change', (e) => {
      if (vnode.extra.passes_bool) p.on_toggle(Boolean(e.target.checked));
      else p.on_toggle();
    });
    const span = document.createElement('span');
    span.textContent = p.label;
    wrap.append(cb, span);
    return wrap;
  }
  if (tag === 'progress_bar') {
    const pct = p.max > 0 ? Math.max(0, Math.min(100, (p.value / p.max) * 100)) : 0;
    const wrap = document.createElement('div');
    wrap.className = cls('b-progress-wrap');
    if (p.id) wrap.id = p.id;
    const head = document.createElement('div');
    head.className = 'b-progress-head';
    const lbl = document.createElement('span');
    lbl.textContent = p.label;
    const pctLbl = document.createElement('span');
    pctLbl.textContent = Math.round(pct) + '%';
    head.append(lbl, pctLbl);
    const track = document.createElement('div');
    track.className = 'b-progress-track';
    track.setAttribute('role', 'progressbar');
    track.setAttribute('aria-label', p.label);
    track.setAttribute('aria-valuenow', String(p.value));
    track.setAttribute('aria-valuemin', '0');
    track.setAttribute('aria-valuemax', String(p.max));
    const fill = document.createElement('div');
    fill.className = 'b-progress-fill';
    fill.style.width = pct.toFixed(1) + '%';
    if (p.color) fill.style.backgroundColor = p.color;
    track.appendChild(fill);
    wrap.append(head, track);
    return wrap;
  }
  if (tag === 'bar_chart') {
    const items = p.items || [];
    const w = p.width || 480;
    const h = p.height || Math.max(120, items.length * 36 + 24);
    const svg = document.createElementNS(_SVG_NS, 'svg');
    svg.setAttribute('class', cls('b-chart'));
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', p.label);
    svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    svg.setAttribute('width', String(w));
    svg.setAttribute('height', String(h));
    if (p.id) svg.id = p.id;
    const maxVal = items.reduce((m, it) => Math.max(m, Number(it.value) || 0), 0) || 1;
    const maxChars = items.reduce((m, it) => Math.max(m, String(it.label).length), 8);
    const labelW = Math.min(Math.floor(w * 0.44), Math.max(115, Math.ceil(maxChars * 7.2) + 14));
    const maxLabelChars = Math.max(10, Math.floor((labelW - 12) / 7.2));
    const valueW = 72;
    const barMaxW = Math.max(40, w - labelW - valueW - 16);
    items.forEach((it, idx) => {
      const y = 12 + idx * 36;
      const val = Number(it.value) || 0;
      const bw = Math.max(2, (Math.max(0, val) / maxVal) * barMaxW);
      const rawLbl = String(it.label);
      const dispLbl = rawLbl.length > maxLabelChars ? rawLbl.slice(0, maxLabelChars - 1) + '…' : rawLbl;
      const tLbl = document.createElementNS(_SVG_NS, 'text');
      tLbl.setAttribute('x', '4');
      tLbl.setAttribute('y', String(y + 18));
      tLbl.setAttribute('fill', 'currentColor');
      tLbl.setAttribute('font-size', '12.5');
      tLbl.textContent = dispLbl;
      const rect = document.createElementNS(_SVG_NS, 'rect');
      rect.setAttribute('x', String(labelW));
      rect.setAttribute('y', String(y + 4));
      rect.setAttribute('width', bw.toFixed(1));
      rect.setAttribute('height', '20');
      rect.setAttribute('rx', '5');
      rect.setAttribute('fill', it.color || p.color || '#3b82f6');
      rect.setAttribute('data-bar-label', rawLbl);
      rect.setAttribute('data-bar-value', String(val));
      const tVal = document.createElementNS(_SVG_NS, 'text');
      tVal.setAttribute('x', String(labelW + bw + 8));
      tVal.setAttribute('y', String(y + 18));
      tVal.setAttribute('fill', 'currentColor');
      tVal.setAttribute('font-size', '12.5');
      tVal.textContent = Number.isInteger(val) ? String(val) : val.toFixed(2);
      svg.append(tLbl, rect, tVal);
    });
    return svg;
  }
  if (tag === 'svg') {
    const svg = document.createElementNS(_SVG_NS, 'svg');
    svg.setAttribute('class', cls('b-svg'));
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', p.label);
    svg.setAttribute('viewBox', `0 0 ${p.width} ${p.height}`);
    svg.setAttribute('width', String(p.width));
    svg.setAttribute('height', String(p.height));
    if (p.id) svg.id = p.id;
    for (const c of vnode.children) svg.appendChild(_b_mount_svg(c));
    return svg;
  }
  return document.createDocumentFragment();
}
"""


def _emit_style_css(styles: tuple[StyleDef, ...]) -> str:
    rules = [_BASE_CSS]
    for s in styles:
        decls: list[str] = []
        p = dict(s.props)
        if "bg" in p:
            decls.append(f"background-color: {p['bg']};")
        if "color" in p:
            decls.append(f"color: {p['color']};")
        if "border_color" in p:
            bw = p.get("border_width", "1px")
            decls.append(f"border: {bw} solid {p['border_color']};")
        elif "border_width" in p:
            decls.append(f"border-width: {p['border_width']}; border-style: solid;")
        if "accent" in p:
            decls.append(f"accent-color: {p['accent']};")
        for bprop, cssprop in (
            ("padding", "padding"),
            ("padding_x", "padding-inline"),
            ("padding_y", "padding-block"),
            ("margin", "margin"),
            ("margin_top", "margin-top"),
            ("margin_bottom", "margin-bottom"),
            ("gap", "gap"),
            ("radius", "border-radius"),
            ("width", "width"),
            ("min_width", "min-width"),
            ("max_width", "max-width"),
            ("height", "height"),
            ("min_height", "min-height"),
            ("size", "font-size"),
            ("weight", "font-weight"),
            ("align", "align-items"),
            ("justify", "justify-content"),
            ("wrap", "flex-wrap"),
            ("shadow", "box-shadow"),
            ("cursor", "cursor"),
            ("text_align", "text-align"),
            ("opacity", "opacity"),
        ):
            if bprop in p:
                decls.append(f"{cssprop}: {p[bprop]};")
        if "columns" in p:
            decls.append(f"grid-template-columns: repeat({p['columns']}, minmax(0, 1fr));")
        if "transition" in p:
            decls.append(f"transition: all {p['transition']} ease;")
        if "max_width" in p and "margin" not in p:
            decls.append("margin-inline: auto;")
        rules.append(f".b-style-{s.name} {{ " + " ".join(decls) + " }")
    return "\n".join(rules)


class WebLowerer(JavaScriptLowerer):
    """Lowers checked BIR into a complete, reactive, self-contained HTML + CSS + JS document."""

    def __init__(self, state_names: set[str] | None = None, style_names: set[str] | None = None):
        super().__init__()
        self._state_names: set[str] = state_names or set()
        self._style_names: set[str] = style_names or set()
        self._locals: set[str] = set()

    def expr(self, e: ExprIR) -> str:
        op, ch, data = e.op, e.operands, e.data
        if op == "name":
            if data not in self._locals:
                if data in self._state_names:
                    return f"_state.{_js_name(data)}"
                if data in self._style_names:
                    return json.dumps(f"b-style-{data}")
            return _js_name(data)
        if op == "action_ref":
            return f"_act_{_js_name(data)}"
        if op == "action_bind":
            args_js = ", ".join(self.expr(c) for c in ch)
            return f"(() => _act_{_js_name(data)}({args_js}))"
        if op == "let_expr":
            b = _js_name(data)
            val_js = self.expr(ch[0])
            prev = set(self._locals)
            self._locals.add(data)
            body_js = self.expr(ch[1])
            self._locals = prev
            return f"((({b}) => ({body_js}))({val_js}))"
        if op == "list_comp":
            b = _js_name(data)
            src = self.expr(ch[0])
            prev = set(self._locals)
            self._locals.add(data)
            elt = self.expr(ch[1])
            cond = self.expr(ch[2]) if len(ch) == 3 else None
            self._locals = prev
            if cond is not None:
                return f"({src}).filter(({b}) => ({cond})).map(({b}) => ({elt}))"
            return f"({src}).map(({b}) => ({elt}))"
        if op == "match":
            scr = self._fresh("scrut")
            parts = [f"const {scr} = ({self.expr(ch[0])});"]
            for arm_node, (vname, binders) in zip(ch[1:], data["arms"]):
                prev = set(self._locals)
                for b in binders:
                    if b != "_":
                        self._locals.add(b)
                arm_js = self.expr(arm_node)
                self._locals = prev
                binds = " ".join(
                    f"const {_js_name(b)} = {scr}.__args[{idx}];"
                    for idx, b in enumerate(binders) if b != "_"
                )
                body = f"{binds} return ({arm_js});"
                if vname is None:
                    parts.append(f"{{ {body} }}")
                else:
                    parts.append(f"if ({scr}.__tag === {json.dumps(vname)}) {{ {body} }}")
            return "(() => { " + " ".join(parts) + " throw new Error('Non-exhaustive match'); })()"
        if op == "ui_node":
            tag = data["tag"]
            prop_names = data["props"]
            has_children = data["has_children"]
            prop_nodes = ch[:-1] if has_children else ch
            props_pairs = ", ".join(f"{json.dumps(k)}: {self.expr(n)}" for k, n in zip(prop_names, prop_nodes))
            children_js = self.expr(ch[-1]) if has_children else "[]"
            extra = {k: v for k, v in data.items() if k not in ("tag", "props", "has_children")}
            return f"_b_ui({json.dumps(tag)}, {{{props_pairs}}}, {children_js}, {json.dumps(extra)})"
        if op == "svg_node":
            tag = data["tag"]
            prop_names = data["props"]
            props_pairs = ", ".join(f"{json.dumps(k)}: {self.expr(n)}" for k, n in zip(prop_names, ch))
            return f"_b_svg_el({json.dumps(tag)}, {{{props_pairs}}})"
        if op == "bind":
            b = _js_name(data)
            val_js = self.expr(ch[0])
            prev = set(self._locals)
            self._locals.add(data)
            body_js = self.expr(ch[1])
            self._locals = prev
            return f"((({b}) => ({body_js}))({val_js}))"
        if op == "each":
            shape = data["shape"]
            binders = data["binders"]
            src_kind = data["source"]
            src_js = self.expr(ch[0])
            prev = set(self._locals)
            for b in binders:
                self._locals.add(b)
            idx = 1
            key_js = self.expr(ch[idx]) if shape == "dict" else None
            if shape == "dict":
                idx += 1
            val_js = self.expr(ch[idx])
            cond_js = f"if (!({self.expr(ch[idx + 1])})) continue; " if data.get("condition") else ""
            self._locals = prev
            src_v = self._fresh("src")
            out_v = self._fresh("out")
            is_dict_src = src_kind == "Dict"
            if len(binders) == 2:
                b0, b1 = _js_name(binders[0]), _js_name(binders[1])
                loop = f"for (const [{b0}, {b1}] of Object.entries({src_v}))"
            else:
                b0 = _js_name(binders[0])
                iter_js = f"Object.keys({src_v})" if is_dict_src else src_v
                loop = f"for (const {b0} of {iter_js})"
            if shape == "dict":
                step = f"{out_v}[{key_js}] = {val_js};"
                init = "{}"
            else:
                step = f"{out_v}.push({val_js});"
                init = "[]"
            return f"(() => {{ const {src_v} = {src_js}; const {out_v} = {init}; {loop} {{ {cond_js}{step} }} return {out_v}; }})()"
        if op == "summarize":
            prev = set(self._locals)
            self._locals.add(data["binder"])
            out = super().expr(e)
            self._locals = prev
            return out
        if op == "history_count":
            prev = set(self._locals)
            self._locals.add(data["past"])
            self._locals.add(data["current"])
            out = super().expr(e)
            self._locals = prev
            return out
        return super().expr(e)

    @staticmethod
    def _referenced_names(node: ExprIR) -> set[str]:
        names: set[str] = set()
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.op == "name" and isinstance(cur.data, str):
                names.add(cur.data)
            stack.extend(cur.operands)
        return names

    def lower_web(self, program: ProgramIR) -> str:
        if not any(v.name == "app" and not v.params for v in program.views):
            raise BError("E_WEB", "b build --target web requires a zero-argument entry view: `view app() = ...`")

        self._state_names = {sv.name for sv in program.state_vars}
        self._style_names = {st.name for st in program.styles}

        css = _emit_style_css(program.styles)
        js_lines = [_WEB_RUNTIME_JS, _JS_TEXT_NUMBERS]

        # Emit functions first (so state initializers and derived lets can call them)
        let_stmts = []
        fn_uses_state: set[str] = set()
        for s in program.statements:
            if s.op == "import":
                raise BError("E_BACKEND", f"Web target does not support host runtime import {s.backend}:{s.target}")
            if s.op == "fn":
                if self._referenced_names(s.expr) & self._state_names:
                    fn_uses_state.add(s.name)
                params = ", ".join(_js_name(n) for n, _ in s.params)
                prev = set(self._locals)
                self._locals = {n for n, _ in s.params}
                fn_lines = [f"function {_js_name(s.name)}({params}) {{"]
                if s.requires is not None:
                    fn_lines.append(f"  _b_assert({self.expr(s.requires)}, {json.dumps(f'Precondition of {s.name} failed')});")
                fn_lines.append(f"  const result = {self.expr(s.expr)};")
                if s.ensures is not None:
                    fn_lines.append(f"  _b_assert({self.expr(s.ensures)}, {json.dumps(f'Postcondition of {s.name} failed')});")
                fn_lines.append("  return result;")
                fn_lines.append("}")
                self._locals = prev
                js_lines.append("\n".join(fn_lines))
            elif s.op == "let":
                let_stmts.append(s)

        # Split static lets (usable inside state initializers) vs reactive lets (depend on state)
        reactive_names: set[str] = set(self._state_names) | fn_uses_state
        static_lets = []
        reactive_lets = []
        for s in let_stmts:
            if self._referenced_names(s.expr) & reactive_names:
                reactive_lets.append(s)
                reactive_names.add(s.name)
            else:
                static_lets.append(s)

        self._locals = set()
        for s in static_lets:
            js_lines.append(f"const {_js_name(s.name)} = {self.expr(s.expr)};")

        # Reactive state object
        state_init_entries = []
        for sv in program.state_vars:
            state_init_entries.append(f"  {_js_name(sv.name)}: {self.expr(sv.init)}")
        js_lines.append("const _state = {\n" + ",\n".join(state_init_entries) + "\n};")

        # Reactive top-level lets (recomputed on every state change)
        for s in reactive_lets:
            js_lines.append(f"let {_js_name(s.name)};")
        recomp_lines = ["function _recompute() {"]
        for s in reactive_lets:
            recomp_lines.append(f"  {_js_name(s.name)} = {self.expr(s.expr)};")
        recomp_lines.append("}")
        js_lines.append("\n".join(recomp_lines))

        # Actions (atomic state updates + recompute + re-render)
        for act in program.actions:
            params = ", ".join(_js_name(n) for n, _ in act.params)
            prev = set(self._locals)
            self._locals = {n for n, _ in act.params}
            alines = [f"function _act_{_js_name(act.name)}({params}) {{"]
            for idx, (tname, rhs) in enumerate(act.updates):
                alines.append(f"  const _next_{idx} = {self.expr(rhs)};")
            for idx, (tname, _) in enumerate(act.updates):
                alines.append(f"  _state.{_js_name(tname)} = _next_{idx};")
            alines.append("  _recompute();")
            alines.append("  _render();")
            alines.append("}")
            self._locals = prev
            js_lines.append("\n".join(alines))

        # Views
        for view in program.views:
            params = ", ".join(_js_name(n) for n, _ in view.params)
            prev = set(self._locals)
            self._locals = {n for n, _ in view.params}
            vlines = [
                f"function {_js_name(view.name)}({params}) {{",
                f"  return {self.expr(view.body)};",
                "}",
            ]
            self._locals = prev
            js_lines.append("\n".join(vlines))

        # Mount & focus-preserving render loop
        js_lines.append("""\
function _render() {
  const root = document.getElementById('b-root');
  if (!root) return;
  const active = document.activeElement;
  const focusKey = active && active.getAttribute ? active.getAttribute('data-b-key') : null;
  let selStart = null, selEnd = null;
  if (focusKey && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA')) {
    try { selStart = active.selectionStart; selEnd = active.selectionEnd; } catch (_) {}
  }
  _b_field_seq = 0;
  const vtree = app();
  root.replaceChildren(_b_mount(vtree));
  if (focusKey) {
    const nextEl = root.querySelector('[data-b-key=' + JSON.stringify(focusKey) + ']');
    if (nextEl) {
      nextEl.focus();
      if (selStart !== null && typeof nextEl.setSelectionRange === 'function') {
        try { nextEl.setSelectionRange(selStart, selEnd); } catch (_) {}
      }
    }
  }
}
_recompute();
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', _render);
} else {
  _render();
}
""")

        # Escape </script> inside JS string payloads if any
        js_code = "\n".join(js_lines).replace("</script>", "<\\/script>")
        page_title = "B Web App"
        for view in program.views:
            if view.name == "app" and view.body.op == "ui_node" and view.body.data.get("tag") == "page":
                if "title" in view.body.data["props"]:
                    ti = view.body.data["props"].index("title")
                    if view.body.operands[ti].op == "literal" and isinstance(view.body.operands[ti].data, str):
                        page_title = view.body.operands[ti].data

        return (
            "<!doctype html>\n"
            "<html lang=\"en\">\n"
            "<head>\n"
            "  <meta charset=\"utf-8\" />\n"
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />\n"
            f"  <title>{html.escape(page_title)}</title>\n"
            "  <style>\n"
            f"{css}\n"
            "  </style>\n"
            "</head>\n"
            "<body>\n"
            "  <div id=\"b-root\"></div>\n"
            "  <script>\n"
            f"{js_code}\n"
            "  </script>\n"
            "</body>\n"
            "</html>\n"
        )
