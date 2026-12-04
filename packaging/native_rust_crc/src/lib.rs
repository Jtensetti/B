use std::ffi::c_ulong;

pub fn checksum(seed: u32, bytes: &[u8]) -> u32 {
    let mut hasher = crc32fast::Hasher::new_with_initial(seed);
    hasher.update(bytes);
    hasher.finalize() ^ if cfg!(feature = "wrong") { 1 } else { 0 }
}

#[no_mangle]
pub unsafe extern "C" fn bee_rust_crc32(seed: c_ulong, data: *const u8, size: usize) -> c_ulong {
    // Bee borrows a contiguous buffer for this synchronous call. A zero-length
    // value may use a null pointer and must not be passed to from_raw_parts.
    let bytes = if size == 0 { &[] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    checksum(seed as u32, bytes) as c_ulong
}

#[no_mangle]
pub extern "C" fn bee_rust_pid() -> c_ulong {
    std::process::id().into()
}
