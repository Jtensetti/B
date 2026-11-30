function tier(days: number): string {
  if (days < 0) {
    return "late";
  }
  if (days === 0) {
    return "same-day";
  }
  if (days <= 2) {
    return "express";
  }
  if (days <= 5) {
    return "standard";
  }
  return "economy";
}

const sampleDays: readonly number[] = [-1, 0, 2, 5, 9];
for (const days of sampleDays) {
  console.log(tier(days));
}
