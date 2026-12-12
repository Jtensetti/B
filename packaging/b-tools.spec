# Executed only while building a distribution. End users need just this directory.
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files
from b_lang.host_sources import _PROJECTS

repo = Path(SPECPATH).resolve().parent
engine = Path(os.environ["BVM"]).resolve()
data = (collect_data_files("lark") + collect_data_files("b_lang", includes=[
    "syntax.lark", "*.json", "*.cjs", "parser-table.xz", "editions/*.xz", "editions/catalog.json", "truths/*.bee", "nativevm/source-units.json"
]) + [(str(repo / "b_lang/edition_worker.py"), "b_lang"), (str(repo / "b_lang/linked_host.py"), "b_lang"), (str(repo / "b_lang/source_abi.py"), "b_lang")])
data.extend((str(repo / "b_lang" / filename), "b_lang") for filename in ("qualification.py", "bpack_link.py", "bpack_host_build.py", "bpack_host_launch.py", "goadapter.py", "csadapter.py"))
# Edition staging reads these modules as source, even if the same modules
# are also imported as bytecode. Keep new Preview helpers in the distribution.
for helper in sorted((repo / "b_lang").glob("_preview_*.py")):
    data.append((str(helper), "b_lang"))
for filename in ("decimal_zeroes.json", "unicode.json"):
    data.append((str(repo / "b_lang/nativevm" / filename), "b_lang/nativevm"))
for host, (project, names) in _PROJECTS.items():
    for name in names:
        data.append((str(repo / project / name), str(Path(f"b_lang/host_{host}") / Path(name).parent)))
for descriptor in ("gohost/describe.go", "rusthost/describe.rs"):
    data.append((str(repo / "b_lang" / descriptor), str(Path("b_lang") / Path(descriptor).parent)))
data.extend((str(repo / "b_lang" / filename), "b_lang")
            for filename in ("composition.py", "discovery.py", "jsmeta.py", "pyasync.py"))
a = Analysis([str(repo / "packaging/standalone.py")], pathex=[str(repo)],
             binaries=[(str(engine), ".")], datas=data,
             hiddenimports=["fractions", "decimal", "ast", "tomllib", "asyncio", "b_lang.cli"],
             excludes=["pytest", "numpy", "scipy", "pandas", "pint", "IPython", "tkinter"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="b", console=True, upx=False)
dist = COLLECT(exe, a.binaries, a.datas, name="b-tools", upx=False)
