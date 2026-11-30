interface ExactDecimal {
  readonly unscaled: bigint;
  readonly scale: number;
}

interface Usd {
  readonly currency: "USD";
  readonly amount: ExactDecimal;
}

interface Sek {
  readonly currency: "SEK";
  readonly amount: ExactDecimal;
}

interface FxRate<From extends string, To extends string> {
  readonly from: From;
  readonly to: To;
  readonly rate: ExactDecimal;
}

function parseDecimal(value: string): ExactDecimal {
  const negative = value.startsWith("-");
  const normalized = negative ? value.slice(1) : value;
  const [wholePart, fracPart = ""] = normalized.split(".");
  const unscaled = BigInt(`${wholePart}${fracPart}`);
  return {
    unscaled: negative ? -unscaled : unscaled,
    scale: fracPart.length,
  };
}

function multiplyDecimal(a: ExactDecimal, b: ExactDecimal): ExactDecimal {
  return {
    unscaled: a.unscaled * b.unscaled,
    scale: a.scale + b.scale,
  };
}

function formatDecimal(d: ExactDecimal): string {
  const sign = d.unscaled < 0n ? "-" : "";
  const abs = d.unscaled < 0n ? -d.unscaled : d.unscaled;
  if (d.scale === 0) {
    return `${sign}${abs}`;
  }
  const factor = 10n ** BigInt(d.scale);
  const whole = abs / factor;
  const frac = (abs % factor)
    .toString()
    .padStart(d.scale, "0")
    .replace(/0+$/, "");
  return frac.length > 0 ? `${sign}${whole}.${frac}` : `${sign}${whole}`;
}

function toSek(usd: Usd, fx: FxRate<"USD", "SEK">): Sek {
  return {
    currency: "SEK",
    amount: multiplyDecimal(usd.amount, fx.rate),
  };
}

const priceUsd: Usd = { currency: "USD", amount: parseDecimal("25") };
const usdToSek: FxRate<"USD", "SEK"> = {
  from: "USD",
  to: "SEK",
  rate: parseDecimal("10.4"),
};

console.log(formatDecimal(toSek(priceUsd, usdToSek).amount));
