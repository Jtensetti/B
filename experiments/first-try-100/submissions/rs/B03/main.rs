use std::fmt;

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
struct Usd(i64);

impl Usd {
    fn from_cents(cents: i64) -> Self {
        Self(cents)
    }
}

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
struct Sek(i64);

impl fmt::Display for Sek {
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

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
struct FxRate(i64);

impl FxRate {
    fn from_hundredths(rate_x100: i64) -> Self {
        Self(rate_x100)
    }
}

fn to_sek(usd: Usd, fx: FxRate) -> Sek {
    let scaled = (usd.0 as i128) * (fx.0 as i128);
    let rounded = if scaled >= 0 {
        (scaled + 50) / 100
    } else {
        (scaled - 50) / 100
    };
    Sek(rounded as i64)
}

fn main() {
    let amount = Usd::from_cents(2500);
    let rate = FxRate::from_hundredths(1040);
    println!("{}", to_sek(amount, rate));
}
