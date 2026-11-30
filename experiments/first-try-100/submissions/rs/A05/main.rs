#[derive(Clone)]
struct Task {
    title: &'static str,
    pts: i64,
    done: bool,
}

fn mark_done(tasks: &[Task], target: &str) -> Vec<Task> {
    tasks
        .iter()
        .map(|t| {
            let mut next = t.clone();
            if next.title == target {
                next.done = true;
            }
            next
        })
        .collect()
}

fn main() {
    let tasks = vec![
        Task {
            title: "API",
            pts: 5,
            done: false,
        },
        Task {
            title: "UI",
            pts: 3,
            done: true,
        },
        Task {
            title: "DB",
            pts: 8,
            done: false,
        },
    ];
    let updated = mark_done(&tasks, "API");
    let done_pts: i64 = updated.iter().filter(|t| t.done).map(|t| t.pts).sum();
    let open_count: usize = updated.iter().filter(|t| !t.done).count();
    println!("{}", done_pts);
    println!("{}", open_count);
}
