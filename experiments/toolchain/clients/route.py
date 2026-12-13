import json
import sys


def classify(days):
    if days < 0:
        return "overdue"
    if days == 0:
        return "now"
    if days <= 3:
        return "soon"
    return "later"


def main():
    counts = json.load(sys.stdin)
    print(json.dumps([classify(days) for days in counts]))


if __name__ == "__main__":
    main()
