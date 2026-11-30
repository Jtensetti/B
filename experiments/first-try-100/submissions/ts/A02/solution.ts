interface Reading {
  readonly site: string;
  readonly temp: number;
  readonly ok: boolean;
}

interface Summary {
  readonly total: number;
  readonly okCount: number;
  readonly okSum: number;
  readonly peak: number;
}

function summarize(readings: readonly Reading[]): Summary {
  let total = 0;
  let okCount = 0;
  let okSum = 0;
  let peak = 0;

  for (const reading of readings) {
    total += 1;
    if (reading.ok) {
      okCount += 1;
      okSum += reading.temp;
      if (okCount === 1 || reading.temp > peak) {
        peak = reading.temp;
      }
    }
  }

  return { total, okCount, okSum, peak };
}

const readings: readonly Reading[] = [
  { site: "N", temp: 18, ok: true },
  { site: "S", temp: 24, ok: true },
  { site: "E", temp: 31, ok: false },
  { site: "W", temp: 15, ok: true },
];

const summary = summarize(readings);
console.log(summary.total);
console.log(summary.okCount);
console.log(summary.okSum);
console.log(summary.peak);
