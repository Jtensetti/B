import json
import sys


def main():
    records = json.load(sys.stdin)
    excess = [max(0, record["used"] - record["limit"]) for record in records]
    print(json.dumps(excess))


if __name__ == "__main__":
    main()
