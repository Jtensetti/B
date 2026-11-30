use std::path::Path;

fn path_extension(p: &Path) -> String {
    match p.extension().and_then(|e| e.to_str()) {
        Some(ext) => format!(".{}", ext),
        None => String::new(),
    }
}

fn main() {
    let joined = Path::new("/var/log").join("app.log");
    println!("{}", joined.display());
    println!("{}", path_extension(Path::new("report.tar.gz")));
}
