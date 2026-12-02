use std::collections::VecDeque;

/// Count complete 17-sample windows whose total exceeds the alert threshold.
pub fn alerts(n: i64) -> i64 {
    let mut window = VecDeque::with_capacity(17);
    let mut sum = 0i64;
    let mut alerts = 0i64;
    for i in 0..n {
        if window.len() == 17 {
            sum -= window.pop_front().unwrap();
        }
        let value = (i * 7 + 5) % 29;
        window.push_back(value);
        sum += value;
        if window.len() == 17 && sum > 245 {
            alerts += 1;
        }
    }
    alerts
}
