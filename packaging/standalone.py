"""Entry point for the complete B tools distribution, including frozen edition readers."""
from pathlib import Path
import os
import runpy
import sys


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--b-edition-worker":
        worker = Path(sys._MEIPASS) / "b_lang" / "edition_worker.py"
        sys.argv = [str(worker), *sys.argv[2:]]
        runpy.run_path(str(worker), run_name="__main__")
        return 0
    from b_lang.cli import main as cli
    binary = "bvm.exe" if os.name == "nt" else "bvm"
    os.environ.setdefault("BVM", str(Path(sys._MEIPASS) / binary))
    return cli()


if __name__ == "__main__":
    raise SystemExit(main())
