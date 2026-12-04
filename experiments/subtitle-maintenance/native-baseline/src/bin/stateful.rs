use serde::{Deserialize, Serialize};
use std::io::{self, Read};

#[derive(Deserialize)]
pub(crate) struct Cue {
    pub(crate) line: i64,
    pub(crate) id: String,
    pub(crate) start: i64,
    pub(crate) end: i64,
    pub(crate) words: i64,
    pub(crate) effect: bool,
}

#[derive(Serialize)]
pub(crate) struct Finding {
    line: i64,
    id: String,
    issue: &'static str,
}

pub(crate) fn audit(rows: Vec<Cue>) -> Result<Vec<Finding>, &'static str> {
    if rows.len() > 1_000_000 {
        return Err("cue limit exceeded");
    }
    let mut findings = Vec::new();
    let (mut previous_start, mut speech, mut sound) = (0, 0, 0);
    for cue in rows {
        if cue.line < 1 || cue.start < previous_start || cue.end < 0 || cue.words < 0 {
            return Err("invalid or out-of-order cue");
        }
        previous_start = cue.start;
        let duration = i128::from(cue.end) - i128::from(cue.start);
        let speech_lead = i128::from(speech) - i128::from(cue.start);
        let floor = match (cue.effect, cue.words) {
            (true, _) => 750,
            (false, 1 | 2) => 550,
            _ => 1000,
        };
        let issue = if duration <= 0 {
            "bad-time"
        } else if cue.start < sound || speech_lead > if cue.effect { 0 } else { 80 } {
            "overlap"
        } else if duration < floor {
            "brief"
        } else {
            "ok"
        };
        if issue != "ok" {
            findings.push(Finding {
                line: cue.line,
                id: if cue.id.is_empty() { "-".to_owned() } else { cue.id },
                issue,
            });
        }
        if duration > 0 {
            let maximum = if cue.effect { &mut sound } else { &mut speech };
            *maximum = (*maximum).max(cue.end);
        }
    }
    Ok(findings)
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = Vec::new();
    io::stdin().read_to_end(&mut input)?;
    let result = audit(serde_json::from_slice(&input)?)?;
    println!("{}", serde_json::to_string(&result)?);
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
