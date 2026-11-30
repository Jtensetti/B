function mean(xs: readonly number[]): number {
  const sum = xs.reduce((acc, value) => acc + value, 0);
  return sum / xs.length;
}

function populationStdDev(xs: readonly number[]): number {
  const avg = mean(xs);
  const variance =
    xs.reduce((acc, value) => acc + (value - avg) ** 2, 0) / xs.length;
  return Math.sqrt(variance);
}

const values: readonly number[] = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0];
console.log(mean(values));
console.log(populationStdDev(values));
