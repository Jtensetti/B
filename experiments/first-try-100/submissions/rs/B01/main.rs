use std::fmt;

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
struct Sek(i64);

impl Sek {
    fn from_ore(ore: i64) -> Self {
        Self(ore)
    }
}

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

fn add_sek(a: Sek, b: Sek) -> Sek {
    Sek(a.0 + b.0)
}

fn main() {
    println!("{}", add_sek(Sek::from_ore(10), Sek::from_ore(20)));
    println!("{}", add_sek(Sek::from_ore(1995), Sek::from_ore(5)));
}
