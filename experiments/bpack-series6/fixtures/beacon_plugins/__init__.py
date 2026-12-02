from importlib.resources import files
import json
import sys


def transmit() -> int:
    code = json.loads(files(__package__).joinpath("codes.json").read_text("ascii"))
    messages = ("SOS", "STANDBY", "READY", "ABORT", "END")
    print("dynamic-ready", flush=True)
    if sys.stdin.readline().strip() != "compute":
        raise ValueError("unexpected command")
    units = 0
    for i in range(610027):
        for letter in messages[(2 * i + 3) % len(messages)]:
            for pulse in code[letter]:
                units += 3 if pulse == "-" else 1
    return units
