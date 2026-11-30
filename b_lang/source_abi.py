"""Recover public quantity annotations before historical readers erase them to numbers."""
import json
from pathlib import Path


def attach(artifact, source):
    try:
        from b_lang.model import parse
    except ImportError:
        return
    definitions = json.loads((Path(__file__).parent / "nativevm/source-units.json").read_text(encoding="utf-8"))["types"]
    def name(t):
        base, args = t
        if not args and base in definitions:
            pieces = [f"{k}^{v}" for k, v in sorted(definitions[base].items())]
            return "Float[" + "*".join(pieces) + "]"
        return base + ("[" + ", ".join(name(a) for a in args) + "]" if args else "")
    functions = {s.get("name"): s for s in artifact["statements"] if s["op"] == "fn"}
    records = {r["name"]: r for r in artifact.get("records", [])}
    # Early editions used a different model. Its BIR can still run; an
    # unannotated quantity ABI cannot authorize a later library replacement.
    for st in parse(source):
        kind = getattr(st, "kind", None)
        if kind in ("fn", "learn") and len(st.parts)>=3:
            key, params, result = st.parts[:3]
            if key not in functions or not result or not isinstance(result, tuple):
                continue
            functions[key]["api_types"] = [name(result), *(name(t) for _,t in params)]
        if kind == "record" and st.parts[0] in records:
            records[st.parts[0]]["api_fields"] = [{"name":n,"type":name(t)} for n,t in st.parts[1]]
