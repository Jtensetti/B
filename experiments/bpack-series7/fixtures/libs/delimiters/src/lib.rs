fn nesting(line: &[u8]) -> i64 {
    let mut stack = Vec::new();
    let mut deepest = 0;
    for &byte in line {
        match byte {
            b'(' => stack.push(b')'),
            b'[' => stack.push(b']'),
            b'{' => stack.push(b'}'),
            closer if stack.pop() == Some(closer) => (),
            _ => return 0,
        }
        deepest = deepest.max(stack.len());
    }
    if stack.is_empty() { deepest as i64 } else { 0 }
}

pub fn depth_total(n: i64) -> i64 {
    let rows: [&[u8]; 6] = [b"({[]})", b"([]){}", b"([)]", b"{[({})]}", b"(()", b"{}[]"];
    let mut total = 0;
    for i in 0..n {
        total += nesting(rows[((5 * i + 2) % 6) as usize]);
    }
    total
}
