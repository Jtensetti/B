from pathlib import Path

from b_lang.cli import main


def test_pollen_gallery_builds_as_a_standalone_page(tmp_path):
    gallery = Path(__file__).resolve().parents[1] / "design" / "pollen" / "gallery.bee"
    html = tmp_path / "pollen.html"
    assert main(["build", str(gallery), "--strict", "--target", "web", "-o", str(html)]) == 0
    source = html.read_text(encoding="utf-8")
    assert "<title>Bee Pollen / Design system</title>" in source
    assert "A little louder." in source
    assert "<script src=" not in source and '<link rel="stylesheet"' not in source
