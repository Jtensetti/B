fn compute_tariff_cents(n: i64) -> i64 {
    n * 200
}

fn tariff(n: i64) -> i64 {
    compute_tariff_cents(n).div_euclid(100)
}

fn main() {
    println!("{}", tariff(7));
}
