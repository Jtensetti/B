import pytest
from b_lang.compiler import compile_b


@pytest.mark.parametrize("empty,full,check", [
    ('[]', '[{"x": true}]', '"x" in (keys[0] ?? {})'),
    ('{}', '{"x": ["x"]}', '"x" in (keys["x"] ?? [])'),
])
def test_empty_branch_collection(empty, full, check):
    for left, right, flag in [(empty, full, True), (full, empty, False)]:
        source = f"""fn has(off: Bool) -> Bool =
    let keys = if off then {left} else {right}
    {check}
"""
        env = {}
        exec(compile_b(source).code, env)
        assert not env['has'](flag)
        assert env['has'](not flag)
