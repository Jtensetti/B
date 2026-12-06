"""Local JSON bindings use the same qualified types as their imported module."""
import json
import os
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_local_json_resolves_qualified_types_before_decoding(tmp_path, frontends):
    model = tmp_path / "model.bee"
    model.write_text("record Invoice { cents: Int, note: Option[Text] }\n")
    client = tmp_path / "invoice.bee"
    client.write_text(
        'import "./model.bee" as m\n'
        'print write_typed_json((let invoices: Option[List[m.Invoice]] = read_json(read_input()) in invoices))\n',
    )
    old = invoke(frontends[1], client, "check", "0.38")
    assert old.returncode and "m.Invoice" in old.stderr, old

    archives = []
    for i, frontend in enumerate(frontends):
        output = tmp_path / f"invoice-{i}.hive"
        result = invoke(frontend, client, "build", PREVIEW, "--target", "hive", "-o", output)
        assert result.returncode == 0, result
        archives.append(output)
    model.unlink()
    client.unlink()

    env = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in archives:
        for payload, expected in (
            ('[{"cents":9007199254740993}]', [{"cents": 9007199254740993, "note": None}]),
            ("null", None),
        ):
            result = subprocess.run([*frontends[1], "run", archive], input=payload, text=True,
                                    capture_output=True, timeout=30, cwd=tmp_path, env=env)
            assert result.returncode == 0 and not result.stderr, result
            assert json.loads(result.stdout) == expected

        result = subprocess.run([*frontends[1], "run", archive], input='[{"cents":"wrong"}]',
                                text=True, capture_output=True, timeout=30, cwd=tmp_path, env=env)
        assert result.returncode and not result.stdout and "expected int" in result.stderr.lower(), result


def test_preview_rejects_an_invalid_qualified_local_annotation_before_sealing(tmp_path, frontends):
    (tmp_path / "model.bee").write_text("record Invoice { cents: Int }\n")
    client = tmp_path / "invoice.bee"
    client.write_text(
        'import "./model.bee" as m\n'
        'print (let item: m.Invoice = "not an invoice" in item.cents)\n',
    )
    output = tmp_path / "approved.hive"
    output.write_bytes(b"accepted archive")
    for frontend in frontends:
        bad = invoke(frontend, client, "build", PREVIEW, "--target", "hive", "-o", output)
        assert bad.returncode and "E_TYPE" in bad.stderr, bad
        assert output.read_bytes() == b"accepted archive"
