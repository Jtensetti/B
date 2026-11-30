"""Retain the public source types when a historical reader erases their representation."""
import json
from pathlib import Path


def attach(artifact, source):
    from b_lang.model import parse
    data = json.loads((Path(__file__).parent / "nativevm/source-units.json").read_text(encoding="utf-8"))

    def dimension(units):
        return "Float[" + "*".join(f"{key}^{power}" for key, power in sorted(units.items())) + "]"

    def name(t):
        base, args = t
        if base in data["types"]:
            return dimension(data["types"][base])
        if base in ("Money", "Pengar") and len(args) == 1:
            currency, inner = args[0]
            if not inner and currency in data["currencies"]:
                return dimension(data["units"][currency][1])
        if base in ("Rate", "Kurs") and len(args) == 2:
            top, bottom = (a[0] for a in args)
            if top in data["currencies"] and bottom in data["currencies"]:
                return dimension({top: 1, bottom: -1}) if top != bottom else "Float"
        return base + ("[" + ", ".join(name(a) for a in args) + "]" if args else "")

    functions = {s["name"]: s for s in artifact["statements"] if s["op"] == "fn"}
    records = {r["name"]: r for r in artifact.get("records", [])}
    for statement in parse(source):
        if statement.kind in ("fn", "learn"):
            key, params, result = statement.parts[:3]
            f = functions.get(key)
            if f is None:
                continue
            return_type = name(result) if result else f.get("type")
            if return_type:
                f["api_types"] = [return_type, *(name(t) for _, t in params)]
                if artifact["version"] == 1:
                    # Early artifacts had only the guards emitted in the function body.
                    f["type"] = return_type
        if statement.kind == "record" and statement.parts[0] in records:
            key, fields = statement.parts
            records[key]["api_fields"] = [{"name": n, "type": name(t)} for n, t in fields]
