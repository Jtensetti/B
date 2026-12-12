use std::io::{self, Read};

#[allow(dead_code)]
#[path = "stateful.rs"]
mod stateful;
use stateful::{audit, Cue};

fn millis(token: &str) -> Option<i64> {
    let (time, ms) = token.split_once('.')?;
    if ms.len() != 3 || !ms.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let parts: Vec<_> = time.split(':').collect();
    let two = |s: &str| {
        if s.len() != 2 || !s.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        let value: i64 = s.parse().ok()?;
        (value < 60).then_some(value)
    };
    let (hours, minute, second) = match parts.as_slice() {
        [m, s] => (0, two(m)?, two(s)?),
        [h, m, s] if (2..=9).contains(&h.len()) && h.bytes().all(|b| b.is_ascii_digit()) => {
            (h.parse().ok()?, two(m)?, two(s)?)
        }
        _ => return None,
    };
    Some(hours * 3_600_000 + minute * 60_000 + second * 1_000 + ms.parse::<i64>().ok()?)
}

fn plain(text: &str) -> Option<String> {
    if text.contains('&') {
        return None;
    }
    let mut parts = text.split('<');
    let first = parts.next()?;
    if first.contains('>') {
        return None;
    }
    let mut plain = first.to_owned();
    for piece in parts {
        let (tag, rest) = piece.split_once('>')?;
        if tag.is_empty() || rest.contains('>') {
            return None;
        }
        plain.push_str(rest);
    }
    Some(plain.trim().to_owned())
}

fn alnum(c: char) -> bool {
    c.is_ascii_alphanumeric() || "ÅÄÖåäöÉéÜüÀàÈèÊêÑñØøÆæß".contains(c)
}

fn words(text: &str) -> Option<i64> {
    let chars: Vec<_> = text.chars().collect();
    let mut count = 0;
    let mut inside = false;
    for (i, &c) in chars.iter().enumerate() {
        if alnum(c) {
            if !inside {
                count += 1;
            }
            inside = true;
        } else if "-'’".contains(c) {
            inside = inside && chars.get(i + 1).copied().is_some_and(alnum);
        } else if " . ,;:!?()[]{}/_–—…“”«»\t\u{a0}\"".contains(c) {
            inside = false;
        } else {
            return None;
        }
    }
    Some(count)
}

fn parse(raw: &str) -> Result<Vec<Cue>, &'static str> {
    if raw.contains('\u{1e}') {
        return Err("unsupported control delimiter");
    }
    let raw = raw.replace("\r\n", "\n").replace('\r', "\n");
    let lines: Vec<_> = raw.split('\n').map(|s| if s.trim().is_empty() { "" } else { s }).collect();
    let first = lines[0].strip_prefix('\u{feff}').unwrap_or(lines[0]);
    if (first != "WEBVTT" && !first.starts_with("WEBVTT ") && !first.starts_with("WEBVTT\t"))
        || first.contains("-->") || lines.get(1).is_some_and(|s| !s.is_empty())
    {
        return Err("invalid WEBVTT header");
    }
    let starts: Vec<_> = (1..lines.len())
        .filter(|&i| !lines[i].is_empty() && lines[i - 1].is_empty()).collect();
    let mut cues = Vec::new();
    for (group, &lo) in starts.iter().enumerate() {
        let first = lines[lo];
        if matches!(first, "NOTE" | "STYLE" | "REGION") || first.starts_with("NOTE ")
            || first.starts_with("NOTE\t")
        {
            continue;
        }
        let hi = starts.get(group + 1).copied().unwrap_or(lines.len());
        let at = if first.contains("-->") { lo } else { lo + 1 };
        if at >= hi || lines[at + 1..hi].iter().any(|line| line.contains("-->")) {
            return Err("invalid cue block");
        }
        let (left, right) = lines[at].split_once("-->").ok_or("missing arrow")?;
        if !left.ends_with([' ', '\t']) || !right.starts_with([' ', '\t']) || right.contains("-->") {
            return Err("invalid arrow spacing");
        }
        let end = right.trim().split([' ', '\t']).next().ok_or("missing end time")?;
        let text = plain(&lines[at + 1..hi].join(" ")).ok_or("unsupported markup")?;
        let effect = text.strip_prefix('[').and_then(|s| s.strip_suffix(']'))
            .is_some_and(|s| !s.is_empty() && !s.contains(['[', ']']));
        cues.push(Cue {
            line: (at + 1) as i64,
            id: if lo == at { String::new() } else { first.to_owned() },
            start: millis(left.trim()).ok_or("invalid start time")?,
            end: millis(end).ok_or("invalid end time")?,
            words: words(&text).ok_or("unsupported text")?,
            effect,
        });
    }
    Ok(cues)
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let result = audit(parse(&input)?)?;
    println!("{}", serde_json::to_string(&result)?);
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
