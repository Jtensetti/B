enum OrderState {
    Draft,
    Paid(i64),
    Shipped(String),
    Cancelled,
}

fn describe(s: &OrderState) -> String {
    match s {
        OrderState::Draft => "draft".to_string(),
        OrderState::Paid(n) => format!("paid:{}", n),
        OrderState::Shipped(code) => format!("shipped:{}", code),
        OrderState::Cancelled => "cancelled".to_string(),
    }
}

fn main() {
    let states = [
        OrderState::Draft,
        OrderState::Paid(250),
        OrderState::Shipped("SE99".to_string()),
        OrderState::Cancelled,
    ];
    for state in &states {
        println!("{}", describe(state));
    }
}
