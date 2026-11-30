"""Export exact rational SI definitions for the independent B source reader."""
import json
from pathlib import Path
from b_lang.units import CURRENCIES, DIMENSION_TYPES, UNITS

ROOT = Path(__file__).resolve().parents[1]
def snapshot():
    return json.dumps({
        "currencies": sorted(CURRENCIES),
        "units": {name: [str(f), dict(d), str(o)] for name, (f, d, o) in sorted(UNITS.items())},
        "knowledge": {p.stem: p.read_text(encoding="utf-8") for p in sorted((ROOT/"b_lang"/"truths").glob("*.bee"))},
        "types": {name: dict(d) for name, d in sorted(DIMENSION_TYPES.items())},
    }, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"

if __name__ == "__main__":
    (ROOT / "b_lang/nativevm/source-units.json").write_text(snapshot(), encoding="utf-8")
