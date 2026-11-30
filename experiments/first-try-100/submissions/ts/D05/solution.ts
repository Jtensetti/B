function computeTariffCents(n: number): number {
  return n * 200;
}

function tariff(n: number): number {
  return Math.floor(computeTariffCents(n) / 100);
}

console.log(tariff(7));
