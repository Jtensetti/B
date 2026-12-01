/// The sum of i mod 97 for 0 <= i < n.
pub fn spin(n: i64) -> i64 {
    let mut s = 0i64;
    let mut i = 0i64;
    while i < n {
        s += i % 97;
        i += 1;
    }
    s
}
