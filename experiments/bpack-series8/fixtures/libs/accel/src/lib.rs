/// Decode a signed 12-bit sample, clip its magnitude and sum squared readings.
pub fn clipped_energy(n: i64) -> i64 {
    let mut total = 0;
    for i in 0..n {
        let field = ((i * 43 + 29) & 4095) as i16;
        let signed = (field << 4) >> 4;
        let bounded = i64::from(signed).clamp(-300, 300);
        total += bounded * bounded;
    }
    total
}
