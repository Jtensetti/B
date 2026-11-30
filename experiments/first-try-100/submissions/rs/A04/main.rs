fn tier(days: i64) -> &'static str {
    match days {
        d if d < 0 => "late",
        0 => "same-day",
        1..=2 => "express",
        3..=5 => "standard",
        _ => "economy",
    }
}

fn main() {
    for days in [-1, 0, 2, 5, 9] {
        println!("{}", tier(days));
    }
}
