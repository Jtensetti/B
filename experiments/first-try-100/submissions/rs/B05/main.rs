use std::fmt;

#[derive(Copy, Clone, Debug)]
struct Celsius(f64);

#[derive(Copy, Clone, Debug)]
struct Fahrenheit(f64);

impl fmt::Display for Fahrenheit {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

fn to_fahrenheit(c: Celsius) -> Fahrenheit {
    Fahrenheit(c.0 * 9.0 / 5.0 + 32.0)
}

fn main() {
    for temp in [Celsius(0.0), Celsius(20.0), Celsius(100.0)] {
        println!("{}", to_fahrenheit(temp));
    }
}
