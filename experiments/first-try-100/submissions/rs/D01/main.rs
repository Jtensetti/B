fn gcd(mut a: i64, mut b: i64) -> i64 {
    a = a.abs();
    b = b.abs();
    while b != 0 {
        let r = a % b;
        a = b;
        b = r;
    }
    a
}

fn main() {
    println!("{}", 3.0_f64.hypot(4.0));
    println!("{}", gcd(48, 18));
}
