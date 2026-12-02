/// Count strides that visit every slot in a 210-slot scheduling wheel.
pub fn interleavings(n: i64) -> i64 {
    let mut count = 0i64;
    for stride in 1..=n {
        let (mut a, mut b) = (stride, 210);
        while b != 0 {
            (a, b) = (b, a % b);
        }
        if a == 1 {
            count += 1;
        }
    }
    count
}
