use std::fmt;

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
struct Usd(i64);

impl Usd {
    fn from_cents(cents: i64) -> Self {
        Self(cents)
    }
}

impl fmt::Display for Usd {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let sign = if self.0 < 0 { "-" } else { "" };
        let abs = self.0.unsigned_abs();
        let whole = abs / 100;
        let frac = abs % 100;
        if frac == 0 {
            write!(f, "{}{}", sign, whole)
        } else if frac % 10 == 0 {
            write!(f, "{}{}.{}", sign, whole, frac / 10)
        } else {
            write!(f, "{}{}.{:02}", sign, whole, frac)
        }
    }
}

fn line_total(unit_price: Usd, qty: i64) -> Usd {
    Usd(unit_price.0 * qty)
}

fn main() {
    println!("{}", line_total(Usd::from_cents(1999), 3));
    println!("{}", line_total(Usd::from_cents(15), 7));
}
