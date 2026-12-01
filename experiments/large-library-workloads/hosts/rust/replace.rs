use std::io;

fn main() {
    let mut line = String::new();
    io::stdin().read_line(&mut line).unwrap();
    let text = line.strip_suffix('\n').unwrap_or(&line);
    println!("{}", text.replace("🦀/Å", "OK"));
}
