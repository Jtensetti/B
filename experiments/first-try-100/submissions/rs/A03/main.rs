fn spikes(xs: &[i64]) -> usize {
    xs.windows(2).filter(|w| w[1] - w[0] >= 5).count()
}

fn main() {
    println!("{}", spikes(&[10, 12, 18, 25, 24, 30]));
    println!("{}", spikes(&[5, 5, 5]));
}
