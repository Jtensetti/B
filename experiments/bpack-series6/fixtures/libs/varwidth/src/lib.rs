/// Return the byte length of a stream of unsigned LEB128 packet identifiers.
pub fn wire_bytes(n: i64) -> i64 {
    let mut total = 0;
    for i in 0..n {
        let mut code = (i * 43 + 37) as u16;
        total += 1;
        while code >= 128 {
            code >>= 7;
            total += 1;
        }
    }
    total
}
