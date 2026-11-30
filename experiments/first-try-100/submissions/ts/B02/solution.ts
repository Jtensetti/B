interface Usd {
  readonly currency: "USD";
  readonly cents: bigint;
}

function usdFromString(amount: string): Usd {
  const negative = amount.startsWith("-");
  const normalized = negative ? amount.slice(1) : amount;
  const [wholePart, fracPart = ""] = normalized.split(".");
  if (fracPart.length > 2) {
    throw new Error(`USD supports at most 2 decimal places: ${amount}`);
  }
  const paddedFrac = fracPart.padEnd(2, "0");
  const totalCents = BigInt(wholePart) * 100n + BigInt(paddedFrac);
  return { currency: "USD", cents: negative ? -totalCents : totalCents };
}

function lineTotal(unitPrice: Usd, qty: number): Usd {
  if (!Number.isInteger(qty)) {
    throw new Error(`Quantity must be an integer: ${qty}`);
  }
  return { currency: "USD", cents: unitPrice.cents * BigInt(qty) };
}

function formatUsd(amount: Usd): string {
  const sign = amount.cents < 0n ? "-" : "";
  const abs = amount.cents < 0n ? -amount.cents : amount.cents;
  const whole = abs / 100n;
  const frac = (abs % 100n).toString().padStart(2, "0").replace(/0+$/, "");
  return frac.length > 0 ? `${sign}${whole}.${frac}` : `${sign}${whole}`;
}

const first = lineTotal(usdFromString("19.99"), 3);
const second = lineTotal(usdFromString("0.15"), 7);

console.log(formatUsd(first));
console.log(formatUsd(second));
