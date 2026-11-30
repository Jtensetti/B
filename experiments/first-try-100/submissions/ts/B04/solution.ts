interface Length {
  readonly kind: "Length";
  readonly meters: number;
}

interface Duration {
  readonly kind: "Duration";
  readonly seconds: number;
}

interface Speed {
  readonly kind: "Speed";
  readonly kmPerHour: number;
}

function km(value: number): Length {
  return { kind: "Length", meters: value * 1000 };
}

function minutes(value: number): Duration {
  return { kind: "Duration", seconds: value * 60 };
}

function avgSpeed(d: Length, t: Duration): Speed {
  const kilometers = d.meters / 1000;
  const hours = t.seconds / 3600;
  return { kind: "Speed", kmPerHour: kilometers / hours };
}

const result = avgSpeed(km(90), minutes(90));
console.log(result.kmPerHour);
