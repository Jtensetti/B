use serde::{Deserialize, Serialize};
use std::io::{self, Read};

#[derive(Deserialize)]
struct Entry {
    amount_cents: i64,
    status: String,
}

#[derive(Default, Serialize)]
struct Report {
    rows: u64,
    settled_count: u64,
    settled_cents: i64,
    pending_count: u64,
    pending_cents: i64,
}

fn rollup(mut input: impl Read) -> Result<Report, String> {
    let mut buffer = Vec::new();
    input.read_to_end(&mut buffer).map_err(|e| e.to_string())?;
    let entries: Vec<Entry> = serde_json::from_slice(&buffer).map_err(|e| e.to_string())?;
    if entries.len() > 1_000_000 {
        return Err("at most 1,000,000 entries".into());
    }
    let mut report = Report { rows: entries.len() as u64, ..Report::default() };
    for entry in entries {
        if !(0..=1_000_000_000_000).contains(&entry.amount_cents) {
            return Err("amount out of range".into());
        }
        match entry.status.as_str() {
            "settled" => {
                report.settled_count += 1;
                report.settled_cents += entry.amount_cents;
            }
            "pending" => {
                report.pending_count += 1;
                report.pending_cents += entry.amount_cents;
            }
            _ => return Err("invalid status".into()),
        }
    }
    Ok(report)
}

fn main() {
    match rollup(io::stdin().lock()) {
        Ok(report) => {
            println!("{}", serde_json::to_string(&report).expect("serializable report"));
        }
        Err(error) => {
            eprintln!("{error}");
            std::process::exit(1);
        }
    }
}
