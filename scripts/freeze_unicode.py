"""Reproduce the standalone engine's Unicode 15.0 case and whitespace tables with Python 3.12."""
import json
from pathlib import Path
import unicodedata


def extend(ranges, i):
    if ranges and ranges[-1][1] == i - 1:
        ranges[-1][1] = i
    else:
        ranges.append([i, i])


def main():
    if unicodedata.unidata_version != '15.0.0':
        raise SystemExit('Use a Python with Unicode 15.0.0 to reproduce these edition tables')
    data = {'unicode_version': unicodedata.unidata_version, 'upper': {}, 'lower': {},
            'cased': [], 'ignorable': [], 'space': [], 'nameStart': [], 'nameContinue': [], 'nonNormalized': []}
    for i in range(0x110000):
        c = chr(i)
        for method in ('upper', 'lower'):
            mapped = getattr(c, method)()
            if mapped != c:
                data[method][c] = mapped
        # A final Greek sigma distinguishes an intervening cased character from
        # one ignored in case-context tests. Freeze that distinction as well.
        if (' ' + c + 'Σ').lower().endswith('ς'):
            extend(data['cased'], i)
        elif ('A' + c + 'Σ').lower().endswith('ς'):
            extend(data['ignorable'], i)
        if c.isalnum() or c == '_':
            if c.isidentifier():
                extend(data['nameStart'], i)
            elif ('A' + c).isidentifier():
                extend(data['nameContinue'], i)
            if unicodedata.normalize('NFKC', c) != c:
                extend(data['nonNormalized'], i)
        if c.isspace():
            extend(data['space'], i)
    path = Path(__file__).resolve().parents[1] / 'b_lang' / 'nativevm' / 'unicode.json'
    path.write_bytes((json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n').encode())


if __name__ == '__main__':
    main()
