function spikes(xs: readonly number[]): number {
  let count = 0;
  for (let i = 1; i < xs.length; i += 1) {
    if (xs[i] - xs[i - 1] >= 5) {
      count += 1;
    }
  }
  return count;
}

console.log(spikes([10, 12, 18, 25, 24, 30]));
console.log(spikes([5, 5, 5]));
