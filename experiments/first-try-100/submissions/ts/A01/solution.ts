type OrderState =
  | { readonly kind: "Draft" }
  | { readonly kind: "Paid"; readonly amount: number }
  | { readonly kind: "Shipped"; readonly code: string }
  | { readonly kind: "Cancelled" };

function assertNever(value: never): never {
  throw new Error(`Unhandled OrderState: ${JSON.stringify(value)}`);
}

function describe(s: OrderState): string {
  switch (s.kind) {
    case "Draft":
      return "draft";
    case "Paid":
      return `paid:${s.amount}`;
    case "Shipped":
      return `shipped:${s.code}`;
    case "Cancelled":
      return "cancelled";
    default:
      return assertNever(s);
  }
}

const states: readonly OrderState[] = [
  { kind: "Draft" },
  { kind: "Paid", amount: 250 },
  { kind: "Shipped", code: "SE99" },
  { kind: "Cancelled" },
];

for (const state of states) {
  console.log(describe(state));
}
