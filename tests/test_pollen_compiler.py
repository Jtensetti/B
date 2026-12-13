"""Build the Pollen compiler with Bee and exercise the resulting Comb."""

from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from b_lang import native
from b_lang.cli import main
from b_lang.web_types import STYLE_PROPS, contrast_ratio, parse_hex_color

ROOT = Path(__file__).resolve().parents[1]
POLLEN = ROOT / "design" / "pollen"
HEADER = "pollen 1\nrequire Day\n"


@pytest.fixture(scope="module")
def compile_pollen(tmp_path_factory):
    if not (os.environ.get("BVM") or shutil.which("bvm") or shutil.which("go")):
        pytest.skip("standalone Bee engine or Go toolchain required")
    vm = native.engine()
    tmp = tmp_path_factory.mktemp("pollen")

    def invoke(*args, source=b""):
        result = subprocess.run(
            [vm, *args], input=source, capture_output=True, timeout=60, cwd=tmp
        )
        assert result.returncode == 0, result.stderr.decode()
        return result.stdout

    compiler = POLLEN / "compiler.bee"
    seed = tmp / "seed.comb"
    hive = tmp / "bootstrap.hive"
    comb = tmp / "pollen.comb"
    for src, target in [(compiler, seed), (ROOT / "bootstrap" / "compiler.bee", hive)]:
        invoke("build", src, "--edition", "0.39-preview", "--target", target.suffix[1:], "-o", target)
    data = invoke("run", hive, source=compiler.read_bytes())
    assert data == seed.read_bytes()
    comb.write_bytes(data)
    invoke("check", comb)

    def run(source):
        return invoke("run", comb, source=source.encode()).decode()

    return run


def build_web(tmp_path, app):
    shutil.copy(POLLEN / "b.toml", tmp_path)
    page = tmp_path / "pollen.html"
    assert main(["build", str(app), "--strict", "--target", "web", "-o", str(page)]) == 0
    return page.read_text(encoding="utf-8")


@pytest.mark.parametrize("alternate", [False, True])
def test_generated_gallery(compile_pollen, tmp_path, alternate):
    source = (POLLEN / "theme.pollen").read_text(encoding="utf-8")
    if alternate:
        source = source.replace("#FEFAF6", "#F6FAFE").replace("space_m 16px", "space_m 20px")
    generated = compile_pollen(source)
    original = (POLLEN / "theme.bee").read_text(encoding="utf-8")
    declarations, views = original.split("\n\nview ", 1)
    if not alternate:
        assert generated == declarations + "\n"
    (tmp_path / "theme.bee").write_text(generated + "\nview " + views, encoding="utf-8")
    gallery = tmp_path / "gallery.bee"
    shutil.copy(POLLEN / gallery.name, gallery)
    html = build_web(tmp_path, gallery)
    bg, padding = ("#f6fafe", 20) if alternate else ("#fefaf6", 16)
    assert f"background-color: {bg}; color: #21182f; padding: {padding}px;" in html
    assert "A little louder." in html
    assert "<script src=" not in html


def test_all_style_properties_in_an_independent_program(compile_pollen, tmp_path):
    props = (
        "bg=paper color=#101010 border_color=#001122 accent=#234567 "
        "padding=1rem padding_x=medium padding_y=1.5px margin=0px margin_top=2px "
        "margin_bottom=1.5rem gap=4px radius=12px width=100pct min_width=1vw "
        "max_width=90vw height=75vh min_height=48px size=1rem border_width=1px "
        "columns=2 transition=120ms opacity=0.75 weight=medium align=stretch "
        "justify=around wrap=nowrap shadow=md cursor=pointer text_align=center"
    )
    assert {pair.split("=")[0] for pair in props.split()} == set(STYLE_PROPS)
    source = HEADER + f"color paper #FFFfff\nlength medium 6px\nrole Day {props}\n"
    generated = compile_pollen(source.replace("\n", "\r\n").replace(" ", "\t"))
    assert generated == compile_pollen(source)
    app = tmp_path / "card.bee"
    app.write_text(
        generated + '\nview app() = page(title: "Seedling", style: Day, [text("Green")])\n',
        encoding="utf-8",
    )
    html = build_web(tmp_path, app)
    assert "<title>Seedling</title>" in html
    assert "transition: all 120ms ease" in html
    assert "opacity: 0.75" in html
    preview = Reference(compile_pollen("render html\n" + source))
    assert set(preview.roles["role-Day"]) == set(STYLE_PROPS)
    assert preview.roles["role-Day"]["weight"] == "medium"
    css = preview.styles["role-Day"]
    assert "font-weight:500;" in css and "padding-inline:6px;" in css
    assert "transition-duration:120ms;" in css and "opacity:0.75;" in css
    assert "grid-template-columns:repeat(2,minmax(0,1fr));" in css
    assert "justify-content:space-around;" in css and "width:100%;" in css


@pytest.mark.parametrize(("source", "error", "line", "detail"), [
    ("", "E_VERSION", 1, "pollen 1"),
    ("\npollen 2", "E_VERSION", 2, "pollen 1"),
    ("pollen 1\nrole Day bg=#FFFFFF", "E_REQUIRE", 2, "require"),
    ("pollen 1\nrequire Day Day", "E_DUPLICATE", 2, "Day"),
    ("pollen 1\nrequire day", "E_ROLE_NAME", 2, "day"),
    ("pollen 1\nrequire Day Night\nrole Day gap=0px", "E_MISSING_ROLE", 2, "Night"),
    (HEADER + "color Day #DECADE", "E_TOKEN_NAME", 3, "Day"),
    (HEADER + "color if #DECADE", "E_TOKEN_NAME", 3, "if"),
    (HEADER + "color ink #DECADE\nlength ink 1rem", "E_DUPLICATE", 4, "line 3"),
    (HEADER + "color ink #00FF1Z", "E_TOKEN_VALUE", 3, "#RRGGBB"),
    (HEADER + "color ink #000000 extra", "E_TOKEN_VALUE", 3, "ink"),
    (HEADER + "length inset -1px", "E_TOKEN_VALUE", 3, "inset"),
    (HEADER + "length inset 4pxpx", "E_TOKEN_VALUE", 3, "inset"),
    (HEADER + "role Day", "E_PROPERTY", 3, "Day"),
    (HEADER + "role Day gap=1px\nrole Day gap=2px", "E_DUPLICATE", 4, "Day"),
    (HEADER + "\nrole Day extends Later gap=1px\nrole Later gap=2px", "E_PARENT", 4, "Later"),
    (HEADER + "role Day extends Day gap=1px", "E_PARENT", 3, "Day"),
    (HEADER + "role Day gap=1px gap=1px", "E_DUPLICATE_PROPERTY", 3, "Day.gap"),
    (HEADER + "role Day gap==1px", "E_PROPERTY", 3, "gap==1px"),
    (HEADER + "role Day fog=red", "E_PROPERTY", 3, "Day.fog"),
    (HEADER + "role Day bg=paper", "E_TYPE", 3, "paper"),
    (HEADER + "color ink #222222\nrole Day size=ink", "E_TYPE", 4, "Day.size"),
    (HEADER + "length m 1px\nrole Day color=m", "E_TYPE", 4, "Day.color"),
    (HEADER + "length tiny 0.0rem\nrole Day size=tiny", "E_VALUE", 4, "Day.size"),
    (HEADER + "role Day weight=heavy", "E_VALUE", 3, "bold"),
    (HEADER + "role Day opacity=1.01", "E_VALUE", 3, "opacity"),
    (HEADER + "role Day transition=1s", "E_VALUE", 3, "ms"),
    (HEADER + "role Day columns=0", "E_VALUE", 3, "columns"),
    (HEADER + "role Day gap=01px", "E_TYPE", 3, "01px"),
    (HEADER + "role Day gap=1e2px", "E_TYPE", 3, "1e2px"),
    (HEADER + "role D}ay gap=1px", "E_ROLE_NAME", 3, "D}ay"),
    (HEADER + 'color ink #112233")', "E_TOKEN_VALUE", 3, "ink"),
    (HEADER + 'role Day align="center"', "E_VALUE", 3, "Day.align"),
    (HEADER + 'role Day gap=1px\nprint "x"', "E_DECLARATION", 4, "print"),
])
def test_rejection_returns_only_a_diagnostic(compile_pollen, source, error, line, detail):
    result = json.loads(compile_pollen(source))
    assert set(result) == {"error", "line", "detail"}
    assert (result["error"], result["line"]) == (error, line)
    assert detail in result["detail"]


@pytest.mark.parametrize(("bg", "ink", "size", "minimum"), [
    ("#ffffff", "#767676", "1.0rem", 4.5),
    ("#ffffff", "#777777", "1.0rem", 4.5),
    ("#FFFFFF", "#909090", "1.166rem", 4.5),
    ("#FFFFFF", "#909090", "1.167rem", 3),
    ("#FFFFFF", "#A0A0A0", "24px", 3),
    ("#5623aa", "#ffffff", "1rem", 4.5),
    ("#337755", "#66eeaa", "1rem", 4.5),
])
def test_contrast_inherits_tokens_and_type(compile_pollen, bg, ink, size, minimum):
    source = (
        HEADER + f"color ink {ink}\nlength font {size}\n"
        "role Base color=ink weight=bold\nrole Heading extends Base size=font\n"
        f"role Day extends Heading bg={bg}"
    )
    generated = compile_pollen(source)
    ratio = contrast_ratio(parse_hex_color(ink)[:3], parse_hex_color(bg)[:3])
    if ratio >= minimum:
        assert "style Day extends Heading" in generated
    else:
        issue = json.loads(generated)
        assert (issue["error"], issue["line"]) == ("E_CONTRAST", 7)
        assert f"{minimum}:1" in issue["detail"]
        assert ink in issue["detail"] and bg in issue["detail"]


@pytest.fixture(scope="module")
def reference_compiler(request, tmp_path_factory):
    """Optionally test a frozen Bee executable without the checkout's bootstrap."""
    if not os.environ.get("POLLEN_BEE"):
        return request.getfixturevalue("compile_pollen")
    driver = Path(os.environ["POLLEN_BEE"]).resolve(strict=True)
    work = tmp_path_factory.mktemp("reference")
    hive = work / "pollen.hive"

    def invoke(*args, source=""):
        proc = subprocess.run(
            [driver, *args], input=source.encode(), cwd=work, timeout=60,
            env={**os.environ, "PATH": "", "BVM": "missing", "PYTHONPATH": "missing"},
            capture_output=True,
        )
        assert proc.returncode == 0, proc.stderr.decode()
        return proc.stdout.decode()

    invoke("build", POLLEN / "compiler.bee", "--edition", "0.39-preview",
           "--target", "hive", "-o", hive)
    return lambda source: invoke("run", hive, source=source)


class Reference(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.ids = set()
        self.targets = set()
        self.tokens = {}
        self.roles = {}
        self.styles = {}
        self.headings = []
        self.summaries = []
        self.item = self.field = self.element = ""
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        assert tag not in {"script", "link", "img", "iframe", "object", "base", "form"}
        attributes = dict(attrs)
        assert not any(key.startswith("on") or key == "src" for key in attributes)
        if "href" in attributes:
            assert attributes["href"].startswith("#")
            self.targets.add(attributes["href"][1:])
        if "aria-labelledby" in attributes:
            self.targets.add(attributes["aria-labelledby"])
        key = attributes.get("id", "")
        if key:
            assert key not in self.ids
            self.ids.add(key)
            if key.startswith(("color-", "length-", "role-")):
                self.item = key
            if key.startswith("role-"):
                self.roles[key] = {}
        if attributes.get("class") == "example":
            self.styles[self.item] = attributes["style"]
        if tag == "summary":
            self.summaries.append(attributes["aria-label"])
        self.element = tag

    def handle_data(self, data):
        if self.element == "h1":
            self.headings.append(data)
        if self.element == "dt":
            self.field = data
        if self.element == "code":
            if self.item.startswith("role-"):
                self.roles[self.item][self.field] = data
            else:
                self.tokens[self.item] = data

    def handle_endtag(self, tag):
        self.element = ""


@pytest.mark.parametrize("alternate", [False, True])
def test_native_reference_covers_every_declaration(reference_compiler, alternate):
    source = (POLLEN / "theme.pollen").read_text(encoding="utf-8")
    if alternate:
        source = source.replace("#FEFAF6", "#F6FAFE").replace("space_m 16px", "space_m 20px")
        source += "\ncolor ocean #124466\nlength rail 45pct\n"
        source += "role Harbour extends PanelNight bg=ocean width=rail\n"
    command = "render html Harbour\n" if alternate else "render html\n"
    output = reference_compiler(command + source)
    assert output.startswith("<!doctype html>")
    assert output.endswith("</html>\n")
    assert "default-src 'none'" in output and "url(" not in output.lower()
    document = Reference(output)
    assert document.headings == ["Harbour" if alternate else "Bee Pollen"]
    assert document.targets <= document.ids

    # Resolve the fixture independently, including inherited properties.
    tokens, roles, bindings = {}, {}, {}
    for line in source.splitlines():
        if not line.strip():
            continue
        kind, name, *args = line.split()
        if kind in {"color", "length"}:
            bindings[name] = tokens[f"{kind}-{name}"] = args[0]
        if kind == "role":
            fields = {}
            if args[0] == "extends":
                fields.update(roles["role-" + args[1]])
                args = args[2:]
            for item in args:
                key, raw = item.split("=")
                fields[key] = bindings.get(raw, raw)
            roles["role-" + name] = fields
    assert len(roles) == (32 if alternate else 31)
    assert len(tokens) == (21 if alternate else 19)
    assert document.tokens == tokens
    assert document.roles == roles
    assert set(document.styles) == set(roles)
    assert len(set(document.summaries)) == len(roles)
    assert "font-weight:700;" in document.styles["role-FieldNight"]
    assert "width:100%;" in document.styles["role-Layout"]
    if alternate:
        assert "background-color:#124466;" in document.styles["role-Harbour"]
        assert "width:45%;" in document.styles["role-Harbour"]
        assert "padding:20px;" in document.styles["role-Day"]
    else:
        assert "padding:16px;" in document.styles["role-Day"]


def test_native_reference_escapes_title_and_reuses_validation(reference_compiler):
    title = '''Sjö & "sea" '</title><script>1</script>' '''
    source = HEADER + "role Day bg=#001122"
    output = reference_compiler(f"render html {title}\n{source}")
    assert Reference(output).headings == [title.strip()]
    assert "&lt;/title&gt;&lt;script&gt;" in output and "&amp;" in output
    assert "color:#FFFFFF;" in output
    assert "No Colours declared." in output
    assert "No Dimensions declared." in output
    invalid = HEADER + "role Day bg=#001122 color=#001122"
    error = reference_compiler("render html\n" + invalid)
    assert error == reference_compiler(invalid)
    assert json.loads(error)["error"] == "E_CONTRAST"
    rejected = reference_compiler("render html\n" + HEADER + "role Day bg=<script>")
    assert "<script>" not in rejected
    assert "<script>" in json.loads(rejected)["detail"]
    assert json.loads(reference_compiler("render xyz\n" + source))["error"] == "E_RENDER"
