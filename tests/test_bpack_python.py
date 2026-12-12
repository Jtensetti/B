"""Explicit Python modules must exist when replacing a previously sealed program."""
import pytest

from b_lang.bpack import build
from b_lang.types import BError


def test_missing_dynamic_module_preserves_original_pack(tmp_path):
    pytest.importorskip("PyInstaller")
    source = tmp_path / "main.bee"
    source.write_text("use py:math as m\nprint m.sqrt(4.0)\n", encoding="utf-8")
    pack = tmp_path / "program.bpack"
    pack.write_bytes(b"previous delivery")
    with pytest.raises(BError, match="missing_bpack_dynamic_provider"):
        build(source, pack, modules=["missing_bpack_dynamic_provider"])
    assert pack.read_bytes() == b"previous delivery"


def test_python_distribution_metadata_and_transitive_resources_survive_provider_removal(tmp_path):
    import shutil
    import subprocess
    from b_lang import native

    pytest.importorskip("PyInstaller")
    project = tmp_path / "source"
    project.mkdir()
    client = project / "app.bee"
    client.write_text("use py:rate_provider as rates\nprint rates.version()\n")
    (project / "rate_provider.py").write_text(
        "from importlib import metadata\ndef version() -> str: return metadata.version(__name__)\n"
    )
    info = project / "rate_provider-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: rate-provider\nVersion: 1.0\n")
    (info / "top_level.txt").write_text("rate_provider\n")
    # The B client names only rate_provider; its Python import pulls in a
    # second package, whose resource path is resolved only at runtime.
    resources = project / "price_tables"
    resources.mkdir()
    (resources / "__init__.py").write_text(
        "from importlib.resources import files\ndef fee(): return files(__package__).joinpath('fee.txt').read_text()\n"
    )
    (resources / "fee.txt").write_text("12")
    unused = project / "unrelated"
    unused.mkdir()
    (unused / "__init__.py").write_text("")
    (unused / "private.txt").write_text("unrelated project data")
    with (project / "rate_provider.py").open("a") as provider:
        provider.write("from price_tables import fee\n")
    with client.open("a") as program:
        program.write("print rates.fee()\n")
    pack = tmp_path / "rates.bpack"
    manifest = build(client, pack)
    paths = [file["path"] for file in manifest["targets"][0]["files"]]
    assert not any("unrelated/private.txt" in path for path in paths)
    shutil.rmtree(project)
    assert subprocess.check_output([native.engine(), "run", pack], text=True) == "1.0\n12\n"


def test_local_namespace_includes_only_reached_resource_packages(tmp_path):
    """Sibling directories can contain unrelated sources and build outputs."""
    import shutil
    import subprocess
    from b_lang import native

    pytest.importorskip("PyInstaller")
    project = tmp_path / "source"
    packages = project / "providers"
    delivery = packages / "delivery"
    data = packages / "tables"
    delivery.mkdir(parents=True)
    data.mkdir()
    client = project / "app.bee"
    client.write_text("use py:providers.delivery.price as rates\nprint rates.fee()\n")
    (delivery / "price.py").write_text(
        "from pathlib import Path\nfrom providers.tables import base\n"
        "def fee() -> int: return base() + int(Path(__file__).with_name('extra.txt').read_text())\n"
    )
    (delivery / "extra.txt").write_text("5")
    # Python resolves price.py before the namespace directory of the same name.
    (delivery / "price").mkdir()
    (delivery / "price" / "note.txt").write_text("resource")
    (data / "__init__.py").write_text(
        "from importlib.resources import files\n"
        "def base(): return int(files(__package__).joinpath('base.txt').read_text())\n"
    )
    (data / "base.txt").write_text("8")
    other = packages / "tariff"
    other.mkdir()
    (other / "tariff.go").write_text("package tariff\n")
    (other / "internal.txt").write_text("unrelated build data")
    pack = tmp_path / "prices.hive"
    manifest = build(client, pack)
    paths = [file["path"] for file in manifest["targets"][0]["files"]]
    assert not any("providers/tariff/" in path for path in paths), paths
    shutil.rmtree(project)
    assert subprocess.check_output([native.engine(), "run", pack], text=True).strip() == "13"
