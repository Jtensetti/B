#![no_std]
#[repr(C)]
pub struct ResultValue {
    number: i64,
    text: *const u8,
    length: usize,
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! { loop {} }

const LIMIT: i64 = 1 << 62;
fn in_range(x: i64) -> bool { (-LIMIT..LIMIT).contains(&x) }

#[no_mangle]
pub unsafe extern "C" fn bee_scalar(args: *const i64, size: usize, out: *mut ResultValue) -> i32 {
    if size != 6 || args.is_null() || out.is_null() { return 0; }
    let &[start,end,spoken,effect_until,words,effect] = &*(args as *const [i64;6]);
    if !in_range(start) || !in_range(end) || !in_range(spoken) ||
       !in_range(effect_until) || !in_range(words) || !(0..=1).contains(&effect) {
       return 0;
    }
    let answer: &[u8] = if end <= start {
        b"bad-time"
    } else if start < effect_until || (effect == 1 && start < spoken) {
        b"overlap"
    } else {
        let lead = spoken - start;
        if !in_range(lead) { return 0; }
        if lead > 80 { b"overlap" } else {
            let duration = end - start;
            if !in_range(duration) { return 0; }
            let threshold = match (effect,words) { (1,_) => 750, (0,1|2) => 550, _ => 1000 };
            if duration < threshold { b"brief" } else { b"ok" }
        }
    };
    out.write(ResultValue { number: 0, text: answer.as_ptr(), length: answer.len() });
    1
}
