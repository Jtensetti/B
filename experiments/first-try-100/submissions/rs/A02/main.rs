#[allow(dead_code)]
struct Reading {
    site: &'static str,
    temp: i64,
    ok: bool,
}

struct Summary {
    total: usize,
    ok_count: usize,
    ok_sum: i64,
    peak: i64,
}

fn summarize(readings: &[Reading]) -> Summary {
    let mut total = 0usize;
    let mut ok_count = 0usize;
    let mut ok_sum = 0i64;
    let mut peak = 0i64;

    for r in readings {
        total += 1;
        if r.ok {
            ok_count += 1;
            ok_sum += r.temp;
            if ok_count == 1 || r.temp > peak {
                peak = r.temp;
            }
        }
    }

    Summary {
        total,
        ok_count,
        ok_sum,
        peak,
    }
}

fn main() {
    let readings = [
        Reading {
            site: "N",
            temp: 18,
            ok: true,
        },
        Reading {
            site: "S",
            temp: 24,
            ok: true,
        },
        Reading {
            site: "E",
            temp: 31,
            ok: false,
        },
        Reading {
            site: "W",
            temp: 15,
            ok: true,
        },
    ];
    let summary = summarize(&readings);
    println!("{}", summary.total);
    println!("{}", summary.ok_count);
    println!("{}", summary.ok_sum);
    println!("{}", summary.peak);
}
