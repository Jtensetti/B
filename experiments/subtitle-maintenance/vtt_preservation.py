"""Check timing-token preservation independently of subtitle policy findings."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ORIGINAL = """\
WEBVTT

NOTE Redigeringsprov

intro
00:00:00.000 --> 00:00:01.000 align:start
<v Talare>Välkommen hit.</v>

00:00:00.919 --> 00:00:01.469
Nu börjar.

ljud
00:00:01.700 --> 00:00:02.500
<i>[applåder]</i>
"""
EXPECTED = [
    ["00:00:00.000", "00:00:01.000"],
    ["00:00:00.919", "00:00:01.469"],
    ["00:00:01.700", "00:00:02.500"],
]


def proof(engine):
    with tempfile.TemporaryDirectory(prefix="bee-vtt-preservation-") as directory:
        root = Path(directory)
        author, target = root / "author", root / "recipient"
        author.mkdir()
        target.mkdir()
        for name in ("vtt-times.bee", "vtt-compare.bee", "vtt_profile.bee"):
            shutil.copy2(HERE / name, author)
        native = target / ("times.exe" if sys.platform == "win32" else "times")
        compare_native = target / ("compare.exe" if sys.platform == "win32" else "compare")
        hive, compare_hive = target / "times.hive", target / "compare.hive"
        for source, binary, archive in (("vtt-times.bee", native, hive),
                                        ("vtt-compare.bee", compare_native, compare_hive)):
            for kind, output in (("native", binary), ("hive", archive)):
                subprocess.run([engine, "build", author / source, "--edition", "0.38",
                                "--target", kind, "-o", output], check=True)
        recipient = Path(shutil.copy2(engine, target / engine.name))
        shutil.rmtree(author)
        env = {"PATH": "", "HOME": str(target), "BPACK_CACHE": str(target / "cache")}
        if sys.platform == "win32":
            import os
            env["SystemRoot"] = os.environ["SystemRoot"]

        revised = ORIGINAL.replace("Välkommen hit.", "Välkomna hit.").replace("Nu börjar.", "Nu kör vi.")
        moved = revised.replace("00:00:01.700", "00:00:01.701")
        moved_expected = EXPECTED[:2] + [["00:00:01.701", "00:00:02.500"]]
        for name, text, expected in (("original", ORIGINAL, EXPECTED), ("edited", revised, EXPECTED),
                                      ("moved", moved, moved_expected)):
            path = root / (name + ".vtt")
            path.write_text(text, encoding="utf-8")
            policy = subprocess.run([sys.executable, HERE / "check.py", path, "--engine", "python"],
                                    text=True, capture_output=True, timeout=30)
            assert (policy.returncode, policy.stdout, policy.stderr) == (1, "9\t-\toverlap\n", ""), policy
            for command in ([native], [recipient, "run", hive]):
                for input_text in (text, "\ufeff" + text.replace("\n", "\r\n")):
                    parsed = subprocess.run(command, input=input_text.encode(), cwd=target, env=env,
                                            capture_output=True, check=True, timeout=30)
                    assert not parsed.stderr and json.loads(parsed.stdout) == expected

        lecture = (HERE / "lecture.vtt").read_bytes()
        ignored = ORIGINAL.replace("intro", "STYLE\n::cue { color: lime; }\n\nREGION\nid:r\n\nintro", 1)
        for command in ([native], [recipient, "run", hive]):
            for raw, expected in ((b"WEBVTT\n", []), (ignored.encode(), EXPECTED)):
                read = subprocess.run(command, input=raw, cwd=target, env=env,
                                      capture_output=True, check=True, timeout=30)
                assert not read.stderr and json.loads(read.stdout) == expected
            read = subprocess.run(command, input=lecture, cwd=target, env=env,
                                  capture_output=True, check=True, timeout=30)
            assert not read.stderr and len(json.loads(read.stdout)) == 8

        removed = revised[:revised.index("\n\nljud")]
        comparisons = (
            (revised, 3, []),
            (moved, 3, [{"cue": 3, "before": EXPECTED[2], "after": moved_expected[2]}]),
            (removed, 2, [{"cue": 3, "before": EXPECTED[2], "after": []}]),
        )
        for command in ([compare_native], [recipient, "run", compare_hive]):
            for text, count, changes in comparisons:
                pair = json.dumps({"original": ORIGINAL, "edited": text}).encode()
                result = subprocess.run(command, input=pair, cwd=target, env=env,
                                        capture_output=True, check=True, timeout=30)
                assert not result.stderr and json.loads(result.stdout) == {
                    "original_count": 3, "edited_count": count, "changes": changes,
                }
            pair = json.dumps({"original": ORIGINAL, "edited": "not WebVTT"}).encode()
            refused = subprocess.run(command, input=pair, cwd=target, env=env,
                                     capture_output=True, timeout=30)
            assert refused.returncode == 1 and not refused.stdout and refused.stderr

        invalid = (
            "WEBVTT\nmetadata", ORIGINAL.removeprefix("WEBVTT"), ORIGINAL.replace("00:00:00.919", "00:00:60.919"),
            ORIGINAL.replace("00:00:01.700", "00:00:00.700"),
            ORIGINAL.replace("00:00:01.700 -->", "00:00:01.700-->"),
            ORIGINAL.replace("Nu börjar.\n\nljud", "Nu börjar.\nljud"),
            ORIGINAL.replace("00:00:01.700", "00:00:01.７00"),
        )
        for command in ([native], [recipient, "run", hive]):
            for text in invalid:
                result = subprocess.run(command, input=text.encode(), cwd=target, env=env,
                                        capture_output=True, timeout=30)
                assert result.returncode == 1 and not result.stdout and result.stderr, result
        print("Timing tokens unchanged after text edits; a 1 ms edit was detected despite unchanged policy findings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    args = parser.parse_args()
    proof(args.bvm.resolve(strict=True))
