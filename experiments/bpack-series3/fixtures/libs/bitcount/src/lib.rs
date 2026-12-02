/// Count the power-of-two boundaries crossed by a monotonic sequence counter.
pub fn shifts(n: i64) -> i64 {
    let mut total = 0i64;
    for counter in 1..=n {
        total += i64::from(counter.trailing_zeros());
    }
    total
}
