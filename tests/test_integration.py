import shutil
import subprocess

import pytest

from b_lang.compiler import compile_b
from b_lang.lowering_js import JavaScriptLowerer
from b_lang.types import BError


def test_physical_constants_follow_lexical_bindings(capsys):
    program = '''let d = 1 km
fn local(x: Length) -> Float =
    let d = x
    d as km
fn inline(x: Length) -> Float = let d = x in d as km
print local(7 km)
print inline(3 km)
print d as km
'''
    exec(compile_b(program, strict=True).code, {})
    assert capsys.readouterr().out.splitlines() == ['7.0', '3.0', '1.0']


@pytest.mark.parametrize('source', [
    'fn read() -> Text pure = read_line()',
    'permit []\nunit tick\nlet line = read_line()',
])
def test_read_line_obeys_effects(source):
    with pytest.raises(BError, match='E_EFFECT.*console'):
        compile_b(source)


def test_declared_scales_respect_physical_definitions():
    compile_b('unit m\nunit km = 1000 m', strict=True)
    for declaration in ('unit km = 2 m', 'unit kg = 1 m'):
        with pytest.raises(BError, match='E_UNIT'):
            compile_b('unit m\n' + declaration)


@pytest.mark.parametrize('statement', ['Parcel(3 kg)', 'Parcel(distance: 3 kg)',
                                       'p with { distance: 3 kg }', 'record { distance: 3 kg }'])
def test_alternate_record_forms_preserve_physical_dimensions(statement):
    source = 'record Parcel { distance: Length }\nlet p = Parcel(3 km)\nlet bad = ' + statement
    with pytest.raises(BError, match='E_UNIT.*Length.*Mass'):
        compile_b(source)


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js required')
@pytest.mark.parametrize(('data', 'accepted'), [('[{"qty":3}]', True), ('[{"qty":"3"}]', False),
                                             ('[{}]', False)])
def test_json_record_guard_agrees_across_backends(tmp_path, data, accepted):
    import json
    source = ('record Row { qty: Int, note: Option[Text] }\n'
              f'let rows: List[Row] = from_json({json.dumps(data)})\nprint json_encode(rows)')
    compiled = compile_b(source, strict=True)
    js_file = tmp_path / 'guard.cjs'
    js_file.write_text(JavaScriptLowerer().lower(compiled.optimized_ir))
    result = subprocess.run(['node', str(js_file)], capture_output=True, text=True)
    if accepted:
        namespace = {}
        exec(compiled.code, namespace)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == namespace['rows'] == [{'qty': 3, 'note': None}]
    else:
        from b_lang.runtime import BBoundaryError
        with pytest.raises(BBoundaryError):
            exec(compiled.code, {})
        assert result.returncode != 0
        assert 'Expected Int' in result.stderr or 'Missing field qty' in result.stderr


def test_anonymous_fallback_fits_a_named_record(capsys):
    program = 'record Quote { price: Float, note: Option[Text] }\n' \
              'fn cost(q: Option[Quote]) = (q ?? {price = 2}).note ?? "ok"\nprint cost(none)'
    exec(compile_b(program, strict=True).code, {})
    assert capsys.readouterr().out.strip() == 'ok'
    with pytest.raises(BError, match='E_TYPE'):
        compile_b(program.replace('price = 2', 'price = "two"'))
