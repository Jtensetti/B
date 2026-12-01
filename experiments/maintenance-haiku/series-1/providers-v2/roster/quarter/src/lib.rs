//! Rounding of worked time. Maintained by the payroll platform team.

/// Rounds hours up to the next tenth of an hour (six minutes). Exact tenths are kept.
/// A tolerance of one second absorbs floating-point noise from minute arithmetic.
pub fn round_up(hours: f64) -> f64 {
    let tenths = hours * 10.0;
    let tolerance = 10.0 / 3600.0;
    (tenths - tolerance).ceil().max(0.0) / 10.0
}
