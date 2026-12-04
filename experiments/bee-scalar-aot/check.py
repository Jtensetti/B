"""Verify machine code emitted from Bee for the released subtitle timing policy."""
import argparse
import ctypes
import hashlib
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "subtitle-maintenance"))
from oracle import boundary_cases

LIMIT = 1 << 62


class Result(ctypes.Structure):
    _fields_ = [("number", ctypes.c_int64), ("text", ctypes.c_void_p), ("length", ctypes.c_size_t)]


def compile_function(bvm, source, name, directory):
    comb = directory / "program.comb"
    asm = directory / "program.S"
    library = directory / "program.so"
    subprocess.run([bvm, "build", source, "--edition", "0.38", "--target", "comb", "-o", comb],
                   check=True)
    asm.write_bytes(subprocess.check_output([bvm, "lab-scalar-asm", comb, name]))
    command = ["cc", "-shared", "-nostdlib", "-Wl,--no-undefined,--build-id=none", asm]
    subprocess.run([*command, "-o", library], check=True)
    rebuilt = directory / "again.so"
    subprocess.run([*command, "-o", rebuilt], check=True)
    assert library.read_bytes() == rebuilt.read_bytes()
    dynamic = subprocess.check_output(["readelf", "-d", library], text=True)
    assert "(NEEDED)" not in dynamic
    return library


def call(library):
    execute = ctypes.CDLL(str(library)).bee_scalar
    execute.argtypes = [ctypes.POINTER(ctypes.c_int64), ctypes.c_size_t, ctypes.POINTER(Result)]
    execute.restype = ctypes.c_int

    def invoke(args):
        raw = (ctypes.c_int64 * len(args))(*args)
        result = Result(123, None, 123)
        accepted = execute(raw, len(raw), ctypes.byref(result))
        if not accepted:
            assert (result.number, result.text, result.length) == (123, None, 123)
            return None
        return ctypes.string_at(result.text, result.length).decode() if result.text else result.number

    return invoke


def proof(bvm):
    with tempfile.TemporaryDirectory(prefix="bee-scalar-aot-") as directory:
        root = Path(directory)
        subtitle = root / "subtitle"
        subtitle.mkdir()
        lib = compile_function(bvm, ROOT / "subtitle-maintenance/rev2.bee", "classify", subtitle)
        exe = call(lib)
        cases = list(boundary_cases(2))
        for args, expected in cases:
            assert exe(args) == expected, args
        assert exe([LIMIT, 2, 0, 0, 1, 0]) is None
        assert exe([1, 2, 0, 0, 1, -1]) is None
        assert exe([1, 2, 0, 0, 1, 2]) is None
        assert exe([1, 2, 0, 0, 1]) is None

        bounded = root / "bounded"
        bounded.mkdir()
        src = bounded / "sum.bee"
        src.write_text("fn sum_two(a: Int, b: Int) -> Int = a + b\n", encoding="utf-8")
        add = call(compile_function(bvm, src, "sum_two", bounded))
        assert add([40, 2]) == 42
        assert add([-LIMIT, 0]) == -LIMIT
        assert add([LIMIT - 1, 1]) is None
        assert add([-LIMIT, -1]) is None
        assert add([-(1 << 63), 0]) is None
        assert add([(1 << 63) - 1, 0]) is None

        src.write_text(
            'fn choose(flag: Bool, a: Int, b: Int) -> Text = '
            'if (if flag then a < b else a > b) and a != b then "på\\u0000går" else ""\n',
            encoding="utf-8",
        )
        nested = root / "nested"
        nested.mkdir()
        choose = call(compile_function(bvm, src, "choose", nested))
        assert choose([1, 4, 5]) == "på\0går"
        assert choose([0, 5, 4]) == "på\0går"
        assert choose([0, 4, 5]) == ""
        assert choose([1, 4, 4]) == ""

        src.write_text("fn division(a: Int, b: Int) -> Float = a / b\n", encoding="utf-8")
        comb = bounded / "unsupported.comb"
        subprocess.run([bvm, "build", src, "--edition", "0.38", "--target", "comb", "-o", comb],
                       check=True)
        refused = subprocess.run([bvm, "lab-scalar-asm", comb, "division"], capture_output=True)
        assert refused.returncode == 1 and not refused.stdout and b"E_AOT:" in refused.stderr
        print(f"{len(cases)} policy cases match; unsupported inputs and overflow rejected")
        size = len(lib.read_bytes())
        digest = hashlib.sha256(lib.read_bytes()).hexdigest()
        print(f"Repeatable ELF: {size} bytes, SHA-256 {digest}, no DT_NEEDED libraries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("this experiment needs Linux x86-64, GNU-style cc/linker, and readelf")
    proof(args.bvm.resolve(strict=True))
