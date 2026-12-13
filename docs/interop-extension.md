# Python wheel compatibility in Bee 0.39 Preview

Bee can check functions from a Python extension module when its wheel
includes supported type declarations. It can also use a separate sibling
stub package from the installation that provides the runtime module.

## Run the two-package example

In a Python environment containing this Bee checkout, install the tested
wheels. The regular hosted Hive build uses PyInstaller. A compatible
`bvm` is needed for replay.

```sh
python -m pip install --only-binary=:all: psutil==7.2.2 types-psutil==7.2.2.20261206 mmh3==5.3.2 pyinstaller==6.22.3
```

Save this as `main.bee` in a new directory.

```bee
use py:psutil as system
use py:mmh3 as hash
print system.pid_exists(-1)
print hash.hash("räksmörgås", 13)
```

Save the following examples as `cases.json`.

```json
{
  "py:psutil.pid_exists": [[-1]],
  "py:mmh3.hash": [["räksmörgås", 13], ["bee", 0]]
}
```

Run the checks and build from that directory. Use `python -m b_lang.cli`
in place of `b` when working from a checkout on `PYTHONPATH`.

```sh
b check main.bee --strict --edition 0.39-preview
b run main.bee --strict --edition 0.39-preview
b qualify main.bee --edition 0.39-preview --cases cases.json
b verify-api main.bee --edition 0.39-preview --require-examples
b build main.bee --strict --edition 0.39-preview --target hive -o app.hive
bvm run app.hive
```

Expected output from both runs

```text
False
1569626065
```

## Evidence and limits

Before this change, strict checking reported two `W_UNCHECKED_FOREIGN`
warnings and refused the program. With the new Preview reader, both
operations had `pyi` signatures, all three recorded examples verified and
the two output lines matched a direct Python call. On macOS arm64 with
CPython 3.14.6, the hosted Hive measured 18,248,219 bytes. Replay used an
empty `PATH` and a fresh cache after moving the source directory and its
installed packages away. This tests the local platform and these wheel
versions. A call such as `pid_exists` still observes the recipient OS.

| Call or declaration | Result in Preview |
| --- | --- |
| `psutil.pid_exists(-1)` | Bee reads `psutil-stubs/__init__.pyi` beside the resolved `psutil` package. |
| `mmh3.hash("räksmörgås", 13)` | Bee reads `mmh3/__init__.pyi` beside the ABI-tagged extension. The key accepts text. |
| `psutil.pid_exists("bad")` | `E_TYPE` expects Int. |
| `mmh3.hash(13)` | `E_TYPE` expects Text. |
| `mmh3.hash_bytes("bee")` | Strict checking rejects the unsupported bytes result. |
| A declared Text result that actually returns an integer | The runtime guard rejects the value. |

The checker requires an installed implementation. It prefers an adjacent
`.pyi`, recognizes extension suffixes for the active Python interpreter,
then looks for a matching sibling `package-stubs` tree. Only supported
signatures in the selected file and named re-exports can be discovered.
The search never borrows declarations from an unrelated installation
later on `sys.path`. These rules cover a subset of Python typing layouts.
They do not resolve arbitrary import hooks, merge partial type packages,
or implement a complete Python type checker.

An input annotated as `str | bytes` or `Union[str, bytes, bytearray]`
can receive a Bee Text. Bee passes the original string and performs no
binary conversion. The rule applies only to a direct parameter. Byte-only
inputs, mixed text/binary results and mutable containers of such unions
remain outside that mapping. A signature is an assumption. Package code
executes during use and qualification, and the examples cover only the
recorded inputs.

Run `python -m pytest -q tests/test_python_package_stubs_preview.py` from
the repository root to exercise the resolver, static errors, runtime type
guards and a relocated Hive using CPython's real `cmath` extension with a
test stub. The published-wheel test requires the three library distributions
above and performs no downloads. Frozen editions retain their own readers.
