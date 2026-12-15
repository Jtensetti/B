"""Preview entrypoint diagnostics without requiring an installed freezer."""
import pytest

from b_lang.bpack_python import _host_script


@pytest.mark.parametrize("edition", ["0.12", "0.37", "0.38"])
def test_historical_host_entrypoint_is_unchanged(edition):
    code = "from b_lang.runtime import BAssertionError\nraise BAssertionError('old')\n"
    assert _host_script(code, edition) == code


@pytest.mark.parametrize("name", [
    "BBoundaryError", "ForeignError", "BAssertionError", "BContractError", "BExampleError",
])
def test_host_expected_errors_use_the_cli_diagnostic(name):
    code = f"from b_lang.runtime import {name}\nraise {name}('fel ☕')\n"
    with pytest.raises(SystemExit) as result:
        exec(_host_script(code, "0.39-preview"), {})
    assert result.value.code == "B run: fel ☕"


@pytest.mark.parametrize("exception", [RuntimeError, AssertionError, ValueError])
def test_host_unexpected_errors_keep_their_traceback(exception):
    code = f"raise {exception.__name__}('host bug')\n"
    with pytest.raises(exception, match="host bug"):
        exec(_host_script(code, "0.39-preview"), {})
