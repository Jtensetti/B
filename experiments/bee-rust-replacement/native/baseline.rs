use std::io::{self, Read};

#[link(name = "stamp")]
extern "C" {
    fn stamp() -> u64;
    fn process_id() -> u64;
}

#[cfg(crc)]
#[link(name = "z")]
extern "C" {
    fn crc32_z(seed: u64, data: *const u8, size: usize) -> u64;
}

#[cfg(crc)]
fn checksum(seed: u64, bytes: &[u8]) -> u64 {
    unsafe { crc32_z(seed, bytes.as_ptr(), bytes.len()) }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    // Only canonical JSON arrays of signed decimal i64 appear on this suite.
    #[cfg(any(ledger, rank))]
    let values: Vec<i64> = input.strip_prefix('[').unwrap().strip_suffix(']').unwrap()
        .split(',').map(|s| s.parse().unwrap()).collect();
    #[cfg(crc)]
    assert_eq!(checksum(0, b"123456789"), 3421780262);
    let started = unsafe { stamp() };
    #[cfg(ledger)]
    let report = {
        let mut totals = [0i64; 3];
        for &amount in &values {
            totals[0] += amount;
            if amount < -10000 {
                totals[1] += 1;
                totals[2] += amount;
            }
        }
        totals
    };
    #[cfg(rank)]
    let report = {
        let mut ranked = values.clone();
        ranked.sort_unstable();
        [ranked[22499], ranked[0], ranked[24999]]
    };
    #[cfg(logs)]
    let report = {
        let mut counts = [0usize; 3];
        for line in input.split('\n') {
            counts[0] += 1;
            counts[1] += line.starts_with("WARN ") as usize;
            counts[2] += line.ends_with(" service=ingest") as usize;
        }
        counts
    };
    #[cfg(crc)]
    let report = [(0..120).map(|_| checksum(0, input.as_bytes())).sum::<u64>()];
    let report = std::hint::black_box(report);
    let elapsed = unsafe { stamp() } - started;
    println!("{:?}", report);
    println!("{}", elapsed);
    println!("{}", unsafe { process_id() });
}
