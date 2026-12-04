use std::io::{self, Read};

fn main() -> io::Result<()> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    for _ in 0..32 {
        println!("{}", bee_crc_fixture::checksum(33, input.as_bytes()));
    }
    Ok(())
}
