use std::fmt;

#[derive(Copy, Clone, Debug)]
struct Length {
    meters: f64,
}

impl Length {
    fn from_km(km: f64) -> Self {
        Self {
            meters: km * 1000.0,
        }
    }

    fn as_km(self) -> f64 {
        self.meters / 1000.0
    }
}

#[derive(Copy, Clone, Debug)]
struct Duration {
    seconds: f64,
}

impl Duration {
    fn from_minutes(minutes: f64) -> Self {
        Self {
            seconds: minutes * 60.0,
        }
    }

    fn as_hours(self) -> f64 {
        self.seconds / 3600.0
    }
}

#[derive(Copy, Clone, Debug)]
struct Speed {
    km_per_h: f64,
}

impl fmt::Display for Speed {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.km_per_h)
    }
}

fn avg_speed(d: Length, t: Duration) -> Speed {
    Speed {
        km_per_h: d.as_km() / t.as_hours(),
    }
}

fn main() {
    let distance = Length::from_km(90.0);
    let elapsed = Duration::from_minutes(90.0);
    println!("{}", avg_speed(distance, elapsed));
}
