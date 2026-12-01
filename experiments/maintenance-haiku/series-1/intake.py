"""Decode the service's inbound records, then run its maintained policy program."""
import json
import subprocess
import sys
from pathlib import Path

from dates import add_days

HERE = Path(__file__).resolve().parent


def provider(command, payload, cwd):
    done = subprocess.run(command, input=json.dumps(payload), cwd=cwd,
                          text=True, capture_output=True, check=True)
    return json.loads(done.stdout)


def restore_date(record, key):
    origin, offset = record.pop(key + "Offset")
    record[key] = add_days(origin, offset)


def run():
    task, *command = sys.argv[1:]
    data = json.load(sys.stdin)
    if task == "dispatch":
        rows = data["orders"]
        batches = [row.pop("carrierDestinations") for row in rows]
        npm_input = {"labels": list(data["catalog"]), "values": [r.pop("catalogLabel") for r in rows]}
    elif task == "roster":
        rows = data["shifts"]
        batches = [row.pop("timeReadings") for row in rows]
        npm_input = {"versions": [e.pop("contractTag") for e in data["employees"]]}
    else:
        rows = data["items"]
        batches = [row.pop("supplierOffers") for row in rows]
        npm_input = {"labels": [r["sku"] for r in rows], "values": [s.pop("articleLabel") for s in data["sales"]]}
    choices = provider(["go", "run", "."], batches, HERE / "go")
    resolved = provider(["node", str(HERE / "resolve.cjs")], npm_input, HERE)
    if task == "dispatch":
        for row, country, product in zip(rows, choices, resolved, strict=True):
            row.update(country=country, product=product)
            restore_date(row, "date")
    elif task == "roster":
        for row, duration in zip(rows, choices, strict=True):
            row["hours"] = duration
            restore_date(row, "date")
        for employee, version in zip(data["employees"], resolved, strict=True):
            employee["contract"] = version
    else:
        for row, supplier in zip(rows, choices, strict=True):
            row["supplier"] = supplier
        for sale, sku in zip(data["sales"], resolved, strict=True):
            sale["sku"] = sku
            restore_date(sale, "date")
    # Output and accepted payload depend on all three providers. Keep their invocation
    # outside every solver's editable source and propagate each provider failure.
    result = subprocess.run(command, input=json.dumps(data).encode() + b"\n")
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    run()
