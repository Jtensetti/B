fn mean(xs: &[f64]) -> f64 {
    xs.iter().sum::<f64>() / (xs.len() as f64)
}

fn pop_std_dev(xs: &[f64]) -> f64 {
    let m = mean(xs);
    let variance = xs.iter().map(|&x| (x - m) * (x - m)).sum::<f64>() / (xs.len() as f64);
    variance.sqrt()
}

fn main() {
    let data = [2.0_f64, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0];
    println!("{}", mean(&data));
    println!("{}", pop_std_dev(&data));
}
