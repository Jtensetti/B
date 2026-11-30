interface Celsius {
  readonly unit: "degC";
  readonly value: number;
}

interface Fahrenheit {
  readonly unit: "degF";
  readonly value: number;
}

function degC(value: number): Celsius {
  return { unit: "degC", value };
}

function toFahrenheit(c: Celsius): Fahrenheit {
  return { unit: "degF", value: (c.value * 9) / 5 + 32 };
}

const temperatures: readonly Celsius[] = [degC(0), degC(20), degC(100)];
for (const temp of temperatures) {
  console.log(toFahrenheit(temp).value);
}
