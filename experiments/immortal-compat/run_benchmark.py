#!/usr/bin/env python3
"""Immortal Backward Compatibility Benchmark for B Tools 0.37.0.

Checks two properties across ten seeded upstream library changes
and every source edition in the shipped catalog:
  1. Zero-downtime preservation: sealing a client produces an offline capsule
     and native executable that keeps running unchanged even when upstream
     libraries break or disappear, and `b upgrade` rejects breaking v2 libraries
     without damaging the working artifact.
  2. Zero-client-edit forward migration: attaching a pure-B compatibility adapter
     (`--adapter` / `[adapters]`) lets the unchanged legacy client (0 bytes edited)
     upgrade onto the breaking v2 library while passing 100% of its archived
     ABI and behavioral contracts.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from b_lang import editions, native
from b_lang.immortal import run_capsule, seal_program, sha256_file, upgrade_capsule

STUDY_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class MutationScenario:
    sid: str
    title: str
    client_edition: str
    client_src: str
    client_stdin: str
    expected_stdout: str
    binding: tuple[str, str]  # (client_fn, "lib.member")
    examples: dict[str, list[dict[str, Any]]]
    v1_src: str
    v2_breaking_src: str
    adapter_src: str


SCENARIOS: list[MutationScenario] = [
    MutationScenario(
        sid="M01_fn_rename",
        title="Function rename (tariff -> compute_tariff) on frozen B 0.1 client",
        client_edition="0.1",
        client_src="fn price(n: Int) -> Int = n\nprint price(7)\n",
        client_stdin="",
        expected_stdout="14\n",
        binding=("price", "rates.tariff"),
        examples={"rates.tariff": [{"args": [0], "output": 0}, {"args": [7], "output": 14}]},
        v1_src="fn tariff(n: Int) -> Int pure = n * 2\n",
        v2_breaking_src="fn compute_tariff(n: Int) -> Int pure = n * 2\n",
        adapter_src="fn tariff(n: Int) -> Int pure = upstream.compute_tariff(n)\n",
    ),
    MutationScenario(
        sid="M02_currency_scale",
        title="Monetary unit scaling (EUR -> cents, x100) on frozen B 0.20.1 client",
        client_edition="0.20.1",
        client_src="fn quote(units: Int) -> Int pure = units\nprint quote(5)\n",
        client_stdin="",
        expected_stdout="250\n",
        binding=("quote", "pricing.eur_quote"),
        examples={"pricing.eur_quote": [{"args": [1], "output": 50}, {"args": [5], "output": 250}]},
        v1_src="fn eur_quote(units: Int) -> Int pure = units * 50\n",
        v2_breaking_src="fn eur_quote(units: Int) -> Int pure = units * 5000\n",
        adapter_src="fn eur_quote(units: Int) -> Int pure = div_euclid(upstream.eur_quote(units), 100)\n",
    ),
    MutationScenario(
        sid="M03_unit_km_to_m",
        title="Physical unit drift (km -> meters, x1000) on frozen B 0.25 client",
        client_edition="0.25",
        client_src="fn dist(hops: Int) -> Float pure = 0.0\nprint dist(3)\n",
        client_stdin="",
        expected_stdout="13.5\n",
        binding=("dist", "geo.route_km"),
        examples={"geo.route_km": [{"args": [1], "output": 4.5}, {"args": [3], "output": 13.5}]},
        v1_src="fn route_km(hops: Int) -> Float pure = hops * 4.5\n",
        v2_breaking_src="fn route_km(hops: Int) -> Float pure = hops * 4500.0\n",
        adapter_src="fn route_km(hops: Int) -> Float pure = upstream.route_km(hops) / 1000.0\n",
    ),
    MutationScenario(
        sid="M04_vat_policy_drift",
        title="Silent VAT-exclusive -> VAT-inclusive (x1.25) policy change",
        client_edition="0.33",
        client_src="fn net_price(qty: Int) -> Float pure = 0.0\nprint net_price(4)\n",
        client_stdin="",
        expected_stdout="400.0\n",
        binding=("net_price", "billing.base_price"),
        examples={"billing.base_price": [{"args": [1], "output": 100.0}, {"args": [4], "output": 400.0}]},
        v1_src="fn base_price(qty: Int) -> Float pure = qty * 100.0\n",
        v2_breaking_src="fn base_price(qty: Int) -> Float pure = qty * 125.0\n",
        adapter_src="fn base_price(qty: Int) -> Float pure = upstream.base_price(qty) / 1.25\n",
    ),
    MutationScenario(
        sid="M05_added_parameter",
        title="Added required parameter (rate(w) -> rate(w, zone)) on B 0.20.1 client",
        client_edition="0.20.1",
        client_src="fn ship(kg: Int) -> Int pure = 0\nprint ship(6)\n",
        client_stdin="",
        expected_stdout="90\n",
        binding=("ship", "carrier.rate"),
        examples={"carrier.rate": [{"args": [2], "output": 30}, {"args": [6], "output": 90}]},
        v1_src="fn rate(kg: Int) -> Int pure = kg * 15\n",
        v2_breaking_src='fn rate(kg: Int, zone: Text) -> Int pure = if zone == "EU" then kg * 15 else kg * 25\n',
        adapter_src='fn rate(kg: Int) -> Int pure = upstream.rate(kg, "EU")\n',
    ),
    MutationScenario(
        sid="M06_swapped_args",
        title="Swapped argument order (discount(price, pct) -> discount(pct, price))",
        client_edition="0.33",
        client_src="fn apply_disc(price: Int, pct: Int) -> Int pure = 0\nprint apply_disc(200, 10)\n",
        client_stdin="",
        expected_stdout="180\n",
        binding=("apply_disc", "promo.discount"),
        examples={"promo.discount": [{"args": [200, 10], "output": 180}, {"args": [100, 25], "output": 75}]},
        v1_src="fn discount(price: Int, pct: Int) -> Int pure = div_euclid(price * (100 - pct), 100)\n",
        v2_breaking_src="fn discount(pct: Int, price: Int) -> Int pure = div_euclid(price * (100 - pct), 100)\n",
        adapter_src="fn discount(price: Int, pct: Int) -> Int pure = upstream.discount(pct, price)\n",
    ),
    MutationScenario(
        sid="M07_record_field_rename",
        title="Return record field renamed (total -> amount_due)",
        client_edition="0.33",
        client_src=(
            "record Summary { total: Int }\n"
            "fn summarize_order(n: Int) -> Summary pure = { total = 0 }\n"
            "print summarize_order(5).total\n"
        ),
        client_stdin="",
        expected_stdout="55\n",
        binding=("summarize_order", "orders.build"),
        examples={"orders.build": [{"args": [5], "output": {"total": 55}}]},
        v1_src="record Summary { total: Int }\nfn build(n: Int) -> Summary pure = { total = n * 10 + 5 }\n",
        v2_breaking_src="record Summary { amount_due: Int }\nfn build(n: Int) -> Summary pure = { amount_due = n * 10 + 5 }\n",
        adapter_src=(
            "record Summary { total: Int }\n"
            "fn build(n: Int) -> Summary pure = Summary { total = upstream.build(n).amount_due }\n"
        ),
    ),
    MutationScenario(
        sid="M08_rounding_mode_change",
        title="Rounding rule changed silently (floor -> ceil) in upstream tax calc",
        client_edition="0.33",
        client_src="fn tax(amount: Int) -> Int pure = 0\nprint tax(15)\n",
        client_stdin="",
        expected_stdout="3\n",
        binding=("tax", "taxlib.vat"),
        examples={"taxlib.vat": [{"args": [15], "output": 3}, {"args": [11], "output": 2}]},
        v1_src="fn vat(amount: Int) -> Int pure = div_euclid(amount * 20, 100)\n",
        v2_breaking_src="fn vat(amount: Int) -> Int pure = div_euclid(amount * 20 + 99, 100)\n",
        adapter_src="fn vat(amount: Int) -> Int pure = if rem_euclid(amount * 20, 100) == 0 then upstream.vat(amount) else upstream.vat(amount) - 1\n",
    ),
    MutationScenario(
        sid="M09_option_return_change",
        title="Return type changed from Int to Option[Int] (none on 0 -> legacy 0)",
        client_edition="0.33",
        client_src="fn lookup(code: Int) -> Int pure = 0\nprint lookup(0)\nprint lookup(3)\n",
        client_stdin="",
        expected_stdout="0\n30\n",
        binding=("lookup", "codes.score"),
        examples={"codes.score": [{"args": [0], "output": 0}, {"args": [3], "output": 30}]},
        v1_src="fn score(code: Int) -> Int pure = code * 10\n",
        v2_breaking_src="fn score(code: Int) -> Option[Int] pure = if code == 0 then none else code * 10\n",
        adapter_src="fn score(code: Int) -> Int pure = upstream.score(code) ?? 0\n",
    ),
    MutationScenario(
        sid="M10_cross_edition_enum_rewrite",
        title="Frozen B 0.1 client upgraded to B 0.37 v2 library using enum/match",
        client_edition="0.1",
        client_src="fn fee(tier: Int) -> Int = tier\nprint fee(2)\n",
        client_stdin="",
        expected_stdout="45\n",
        binding=("fee", "plans.cost"),
        examples={"plans.cost": [{"args": [1], "output": 15}, {"args": [2], "output": 45}]},
        v1_src="fn cost(tier: Int) -> Int pure = if tier == 1 then 15 else 45\n",
        v2_breaking_src=(
            "enum Plan { Basic, Pro }\n"
            "fn plan_cost(p: Plan) -> Int pure = match p {\n"
            "    Plan.Basic => 15,\n"
            "    Plan.Pro => 45\n"
            "}\n"
            "fn cost_by_code(code: Int) -> Int pure = plan_cost(if code == 1 then Plan.Basic else Plan.Pro)\n"
        ),
        adapter_src="fn cost(tier: Int) -> Int pure = upstream.cost_by_code(tier)\n",
    ),
]


def _build_lib(bvm: str, src: Path, out: Path, edition: str = "0.33") -> None:
    res = subprocess.run([bvm, "build", str(src), "--edition", edition, "--target", "bir", "-o", str(out)],
                         capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to compile lib {src}: {res.stderr}\n{res.stdout}")


def run_all(observations: Path | None = None) -> dict[str, Any]:
    bvm = native.engine()
    results = []

    with tempfile.TemporaryDirectory(prefix="b-immortal-bench-") as td:
        root = Path(td)
        for sc in SCENARIOS:
            sdir = root / sc.sid
            sdir.mkdir()
            lib_alias, _ = sc.binding[1].split(".", 1)

            v1_src = sdir / "lib_v1.bee"
            v1_src.write_text(sc.v1_src, encoding="utf-8")
            v1_bir = sdir / "lib_v1.bir"
            _build_lib(bvm, v1_src, v1_bir)

            v2_src = sdir / "lib_v2.bee"
            v2_src.write_text(sc.v2_breaking_src, encoding="utf-8")
            v2_bir = sdir / "lib_v2.bir"
            _build_lib(bvm, v2_src, v2_bir)

            adapter_src = sdir / "adapter.bee"
            adapter_src.write_text(sc.adapter_src, encoding="utf-8")

            client_src = sdir / "client.bee"
            client_src.write_text(sc.client_src, encoding="utf-8")
            client_hash_before = sha256_file(client_src)

            examples_path = sdir / "contracts.json"
            examples_path.write_text(json.dumps(sc.examples, indent=2), encoding="utf-8")

            (sdir / "b.toml").write_text(
                f'[language]\nedition = "{sc.client_edition}"\n'
                f'[libraries]\n{lib_alias} = "lib_v1.bir"\n'
                f'[bindings]\n{sc.binding[0]} = "{sc.binding[1]}"\n'
                f'[compatibility]\nexamples = "contracts.json"\n',
                encoding="utf-8",
            )

            capsule = sdir / "app.bcapsule.json"
            exe = sdir / ("app_exe.exe" if os.name == "nt" else "app_exe")
            seal_program(client_src, capsule, native_out=exe)

            # Verify sealed capsule & native executable run even after v1 library is deleted
            v1_bir.unlink()
            rc_cap_v1, out_cap_v1, _ = run_capsule(capsule, stdin_text=sc.client_stdin)
            r_exe_v1 = subprocess.run([str(exe)], input=sc.client_stdin, text=True, capture_output=True)
            v1_ok = (rc_cap_v1 == 0 and out_cap_v1 == sc.expected_stdout and r_exe_v1.returncode == 0 and r_exe_v1.stdout == sc.expected_stdout)

            # Attempt raw breaking upgrade (must be rejected & preserve working capsule/exe!)
            old_cap_bytes = capsule.read_bytes()
            old_exe_bytes = exe.read_bytes()
            raw_upgrade = upgrade_capsule(capsule, lib_alias, v2_bir, native_out=exe)
            breaking_blocked = (
                not raw_upgrade["upgraded"]
                and raw_upgrade["status"] == "preserved"
                and capsule.read_bytes() == old_cap_bytes
                and exe.read_bytes() == old_exe_bytes
                and bool(raw_upgrade.get("suggested_adapter"))
            )
            # Re-verify capsule & exe still run identically after blocked upgrade
            rc_after_block, out_after_block, _ = run_capsule(capsule, stdin_text=sc.client_stdin)
            zero_downtime = breaking_blocked and rc_after_block == 0 and out_after_block == sc.expected_stdout

            # Upgrade seamlessly with pure-B compatibility adapter (0 bytes edited in legacy client!)
            shim_upgrade = upgrade_capsule(capsule, lib_alias, v2_bir, adapter_source=adapter_src, native_out=exe)
            rc_cap_v2, out_cap_v2, _ = run_capsule(capsule, stdin_text=sc.client_stdin)
            r_exe_v2 = subprocess.run([str(exe)], input=sc.client_stdin, text=True, capture_output=True)
            client_hash_after = sha256_file(client_src)
            shim_ok = (
                shim_upgrade["upgraded"]
                and shim_upgrade["client_bytes_changed"] == 0
                and client_hash_before == client_hash_after
                and rc_cap_v2 == 0 and out_cap_v2 == sc.expected_stdout
                and r_exe_v2.returncode == 0 and r_exe_v2.stdout == sc.expected_stdout
            )

            results.append({
                "id": sc.sid,
                "title": sc.title,
                "client_edition": sc.client_edition,
                "sealed_offline_ok": v1_ok,
                "breaking_v2_blocked_and_preserved": zero_downtime,
                "blocked_diagnostic": raw_upgrade.get("diagnostic", ""),
                "adapter_upgrade_ok": shim_ok,
                "client_bytes_changed": 0 if client_hash_before == client_hash_after else -1,
            })

        # Seal and execute an unchanged program from each archived edition.
        edition_results = []
        for ed in editions.catalog():
            ed_dir = root / f"ed_{ed.replace('.', '_')}"
            ed_dir.mkdir()
            f = ed_dir / "hello.bee"
            f.write_text("fn double(n: Int) -> Int = n + n\nprint double(21)\n", encoding="utf-8")
            cap = ed_dir / "hello.bcapsule.json"
            seal_program(f, cap, edition=ed)
            rc, out, err = run_capsule(cap)
            edition_results.append({"edition": ed, "ok": rc == 0 and out == "42\n", "error": err.strip()})

    summary = {
        "benchmark": "Immortal Backward Compatibility & Adapter Suite (B Tools 0.37.0)",
        "mutation_scenarios": len(results),
        "sealed_offline_passed": sum(1 for r in results if r["sealed_offline_ok"]),
        "breaking_upgrades_blocked_and_preserved": sum(1 for r in results if r["breaking_v2_blocked_and_preserved"]),
        "zero_client_edit_adapter_upgrades_passed": sum(1 for r in results if r["adapter_upgrade_ok"]),
        "historical_editions_total": len(edition_results),
        "historical_editions_passed": sum(1 for r in edition_results if r["ok"]),
        "scenarios": results,
        "editions": edition_results,
    }
    if observations is not None:
        # A platform measurement: write only the observations, never the published study files.
        Path(observations).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return summary
    (STUDY_DIR / "results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md = [
        "# Immortal Backward Compatibility Suite (B Tools 0.37.0)",
        "",
        "This suite runs an unchanged program under every archived source edition, removes old providers and tests ten breaking library updates against archived consumer contracts.",
        "",
        "## Headline Summary",
        "",
        "| Check | Result |",
        "|---|---:|",
        f"| Historical source editions sealed & executed offline (`bvm`) | **{summary['historical_editions_passed']} / {summary['historical_editions_total']}** |",
        f"| Sealed capsules surviving deleted v1 library | **{summary['sealed_offline_passed']} / {summary['mutation_scenarios']}** |",
        f"| Breaking v2 upgrades rejected with zero downtime (working binary preserved) | **{summary['breaking_upgrades_blocked_and_preserved']} / {summary['mutation_scenarios']}** |",
        f"| Zero-client-edit (`0` bytes changed) upgrades via checked B adapters | **{summary['zero_client_edit_adapter_upgrades_passed']} / {summary['mutation_scenarios']}** |",
        "",
        "## Scenarios",
        "",
        "| ID | Client Edition | Breaking Library Change | Blocked & Preserved | Adapter Upgrade (0 Client Edits) |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        md.append(
            f"| `{r['id']}` | `{r['client_edition']}` | {r['title']} | "
            f"{'PASS' if r['breaking_v2_blocked_and_preserved'] else 'FAIL'} | "
            f"{'PASS' if r['adapter_upgrade_ok'] else 'FAIL'} |"
        )
    md.extend(["", "## Reproduce", "", "```bash", "python3 experiments/immortal-compat/run_benchmark.py", "```"])
    (STUDY_DIR / "README.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Immortal compatibility benchmark")
    parser.add_argument("--out", type=Path, help="write this platform's observations here instead of the study files")
    s = run_all(parser.parse_args().out)
    print(f"Editions sealed & run:   {s['historical_editions_passed']}/{s['historical_editions_total']}")
    print(f"Offline survival:        {s['sealed_offline_passed']}/{s['mutation_scenarios']}")
    print(f"Breaking v2 preserved:   {s['breaking_upgrades_blocked_and_preserved']}/{s['mutation_scenarios']}")
    print(f"Zero-edit shim upgrades: {s['zero_client_edit_adapter_upgrades_passed']}/{s['mutation_scenarios']}")
    assert s["historical_editions_passed"] == s["historical_editions_total"]
    assert s["sealed_offline_passed"] == s["mutation_scenarios"]
    assert s["breaking_upgrades_blocked_and_preserved"] == s["mutation_scenarios"]
    assert s["zero_client_edit_adapter_upgrades_passed"] == s["mutation_scenarios"]
