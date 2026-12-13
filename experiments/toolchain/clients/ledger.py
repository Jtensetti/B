import json
import sys


def main():
    records = json.load(sys.stdin)
    total = 0
    posted = 0
    for record in records:
        if record["posted"]:
            posted += 1
            if record["amount"] > 0:
                total += record["amount"]
    print(json.dumps([total, posted, len(records) - posted]))


if __name__ == "__main__":
    main()
