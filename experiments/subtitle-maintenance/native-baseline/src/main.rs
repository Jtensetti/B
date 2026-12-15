use serde::Deserialize;
use std::io::{self, Read};

#[derive(Deserialize)]
struct Cue {
    start: i64,
    end: i64,
    spoken_until: i64,
    effect_until: i64,
    words: i64,
    effect: bool,
}

impl Cue {
    fn issue(&self) -> &'static str {
        let start = i128::from(self.start);
        let duration = i128::from(self.end) - start;
        if duration <= 0 {
            return "bad-time";
        }
        let speech_lead = i128::from(self.spoken_until) - start;
        if i128::from(self.effect_until) > start || speech_lead > if self.effect { 0 } else { 80 } {
            return "overlap";
        }
        let floor = match (self.effect, self.words) {
            (true, _) => 750,
            (false, 1 | 2) => 550,
            _ => 1000,
        };
        if duration < floor { "brief" } else { "ok" }
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = Vec::new();
    io::stdin().read_to_end(&mut input)?;
    let cues: Vec<Cue> = serde_json::from_slice(&input)?;
    if cues.len() > 1_000_000 || cues.iter().any(|cue| cue.words < 0) {
        return Err("cue count or word count outside contract".into());
    }
    let issues: Vec<_> = cues.iter().map(Cue::issue).collect();
    println!("{}", serde_json::to_string(&issues)?);
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
