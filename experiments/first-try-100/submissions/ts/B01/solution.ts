interface Sek {
  readonly currency: "SEK";
  readonly ore: bigint;
}

function sekFromString(amount: string): Sek {
  const negative = amount.startsWith("-");
  const normalized = negative ? amount.slice(1) : amount;
  const [wholePart, fracPart = ""] = normalized.split(".");
  if (fracPart.length > 2) {
    throw new Error(`SEK supports at most 2 decimal places: ${amount}`);
  }
  const paddedFrac = fracPart.padEnd(2, "0");
  const totalOre = BigInt(wholePart) * 100n + BigInt(paddedFrac);
  return { currency: "SEK", ore: negative ? -totalOre : totalOre };
}

function addSek(a: Sek, b: Sek): Sek {
  return { currency: "SEK", ore: a.ore + b.ore };
}

function formatSek(amount: Sek): string {
  const sign = amount.ore < 0n ? "-" : "";
  const abs = amount.ore < 0n ? -amount.ore : amount.ore;
  const whole = abs / 100n;
  const frac = (abs % 100n).toString().padStart(2, "0").replace(/0+$/, "");
  return frac.length > 0 ? `${sign}${whole}.${frac}` : `${sign}${whole}`;
}

const first = addSek(sekFromString("0.1"), sekFromString("0.2"));
const second = addSek(sekFromString("19.95"), sekFromString("0.05"));

console.log(formatSek(first));
console.log(formatSek(second));
