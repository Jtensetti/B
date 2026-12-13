"""Preserve original submissions. Judge exact JSON scalar types as well as values."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def samples(task):
    rng = random.Random(20261213)
    for i in range(14):
        values = ([] if i == 0 else
                  [-6, -1, 0, 1, 2, 3, 4, 5, 2**53 + 1] if i == 1 else
                  [rng.randint(-30, 30) for _ in range(2 ** (i - 2))])
        if task == 'ledger':
            data = [dict(account='Å' + str(j % 3), posted=(j % 3 != 1), amount=x)
                    for j, x in enumerate(values)]
            posted = [r['amount'] for r in data if r['posted']]
            expected = [sum(max(0, n) for n in posted), len(posted), len(data) - len(posted)]
        elif task == 'quota':
            data = [dict(used=abs(x), limit=j % 5) for j, x in enumerate(values)]
            expected = [max(0, r['used'] - r['limit']) for r in data]
        else:
            data = values
            expected = ['overdue' if x < 0 else 'now' if x == 0 else
                        'soon' if x <= 3 else 'later' for x in data]
        yield data, expected


def score(tool, source):
    task = source.stem
    report = dict(bytes=source.stat().st_size, passed=0, failed=[])
    with tempfile.TemporaryDirectory() as work:
        app = Path(work) / source.name
        app.write_bytes(source.read_bytes())
        if source.suffix == '.bee':
            target = app.with_suffix('.comb')
            build = subprocess.run([tool, 'build', app, '--target', 'comb', '-o', target],
                                   cwd=work, capture_output=True, timeout=30)
            if build.returncode or build.stderr or build.stdout or not target.exists():
                report['build_failure'] = build.stderr.decode(errors='replace').replace(str(app), app.name)[:200]
                return report
            command = [tool, 'run', target]
        else:
            command = [sys.executable, '-I', '-B', app]
        for i, (data, expected) in enumerate(samples(task)):
            try:
                result = subprocess.run(command, input=json.dumps(data, ensure_ascii=False).encode(),
                                        capture_output=True, cwd=work, timeout=30)
                if (result.returncode or result.stderr or
                        json.dumps(json.loads(result.stdout)) != json.dumps(expected)):
                    report['failed'].append(i)
                else:
                    report['passed'] += 1
            except (ValueError, subprocess.TimeoutExpired):
                report['failed'].append(i)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bee', type=Path, required=True)
    args = parser.parse_args()
    tool = args.bee.resolve(strict=True)
    report = {}
    for line in (ROOT / 'first.sha256').read_text().splitlines():
        digest, name = line.split()
        path = ROOT / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'changed first submission: {name}')
        report[name] = score(tool, path)
    required = {task + ext for task in ('ledger','quota','route') for ext in ('.bee','.py')}
    if set(report) != required:
        raise ValueError('incomplete evaluation')
    print(json.dumps(report, indent=2))
    sys.exit(0 if all(row['passed'] == 14 for row in report.values()) else 1)
