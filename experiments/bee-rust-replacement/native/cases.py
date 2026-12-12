"""Fixed inputs, edits and independent answers for the Linux native comparison."""
import json
import random
import zlib

EDITS = {
    "ledger": ("-10000", "-50000"),
    "rank": ("22499", "23749"),
    "logs": ('"WARN "', '"ERROR "'),
    "crc": ("crc(0, data)", "crc(1, data)"),
}
PAIRS = 7
DEADLINE_NS = 500_000_000


def case(name, edited=False):
    rng = random.Random(20261212)
    if name == "ledger":
        values = [rng.randint(-100_000, 900_000) for _ in range(25000)]
        flagged = [n for n in values if n < (-50000 if edited else -10000)]
        report = [sum(values), len(flagged), sum(flagged)]
    elif name == "rank":
        values = [rng.randint(-10**16, 10**16) for _ in range(25000)]
        values[:5] = [9007199254740992, 9007199254740993, -9007199254740993, 0, 0]
        ranked = sorted(values)
        report = [ranked[23749 if edited else 22499], min(values), max(values)]
    elif name == "logs":
        lines = [rng.choice(("WARN ", "INFO ", "INFO ", "ERROR ")) + f"Åtgärd {i} " +
                 rng.choice(("service=ingest", "service=auth")) for i in range(25000)]
        lines.append("")
        return "\n".join(lines).encode(), [
            len(lines), sum(line.startswith("ERROR " if edited else "WARN ") for line in lines),
            sum(line.endswith(" service=ingest") for line in lines)]
    elif name == "crc":
        data = (b"A Bee zlib workload. " * 50000)[:1024 * 1024]
        return data, [120 * zlib.crc32(data, int(edited))]
    else:
        raise ValueError(name)
    return json.dumps(values, separators=(",", ":")).encode(), report


def edit(name, text, rust):
    before, after = EDITS[name]
    if rust and name == "crc":
        before, after = "checksum(0, input", "checksum(1, input"
    if before not in text:
        raise ValueError(f"{name} edit no longer applies")
    return text.replace(before, after)
