//! Checks that a packslip bundle was signed with an app's own key, for that app, and gives back what was signed.
//!
//! This is the only cryptography in blood-updater. Nothing in a bundle is looked at, other than what's needed to
//! check its signature, before the signature is known to be good. The rest of the updater only sees the signed bytes.
#![cfg_attr(feature = "embedded", no_std)]
extern crate alloc;

use alloc::{string::String, vec::Vec};
use base64::{Engine, engine::general_purpose::STANDARD};
use ed25519_dalek::{Signature, VerifyingKey};
use serde::Deserialize;

/// Far more than a release needs, and little enough to refuse a file that's only there to fill the memory.
const MAX_BUNDLE: usize = 4 << 20;
const PAYLOAD_TYPE: &str = "application/vnd.in-toto+json";
const STATEMENT: &str = "https://in-toto.io/Statement/v1";
const PREDICATE: &str = "https://packslip.dev/release/v1";

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
#[repr(i32)]
pub enum Refusal {
    /// The app's own key can't be read: a mistake in the app.
    BadKey = 1,
    /// Not a bundle, or one with a shape this doesn't know.
    Malformed = 2,
    /// Not signed with the app's key.
    WrongSigner = 3,
    /// Signed with the app's key, for something else.
    WrongProject = 4,
    /// The caller's buffer is too small. The size it takes was written to `len`.
    TooSmall = 5,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Bundle {
    dsse_envelope: Envelope,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Envelope {
    payload: String,
    payload_type: String,
    signatures: Vec<Signed>,
}

#[derive(Deserialize)]
struct Signed {
    sig: String,
}

#[derive(Deserialize)]
struct Statement {
    #[serde(rename = "_type")]
    kind: String,
    #[serde(rename = "predicateType")]
    predicate_type: String,
    predicate: Predicate,
}

#[derive(Deserialize)]
struct Predicate {
    project: String,
}

/// Reads the public key `packslip keygen` writes: the whole `.pub` file, or only its second line.
fn read_key(text: &str) -> Option<VerifyingKey> {
    let line = text.lines().map(str::trim).rfind(|l| !l.is_empty())?;
    let raw = STANDARD.decode(line).ok()?;
    // Minisign's format: "Ed", an 8-byte key id, and the key.
    if raw.len() != 42 || &raw[..2] != b"Ed" {
        return None;
    }
    let key = VerifyingKey::from_bytes(raw[10..].try_into().ok()?).ok()?;
    // Anybody can make signatures that such a key accepts.
    (!key.is_weak()).then_some(key)
}

/// What DSSE signs: the payload's type and the payload, each with its length.
fn signed_bytes(kind: &str, payload: &[u8]) -> Vec<u8> {
    let mut out = alloc::format!("DSSEv1 {} {} {} ", kind.len(), kind, payload.len()).into_bytes();
    out.extend_from_slice(payload);
    out
}

/// The signed statement in `bundle`, once `key` is known to have signed it for `project`.
pub fn open(bundle: &[u8], key: &str, project: &str) -> Result<Vec<u8>, Refusal> {
    let key = read_key(key).ok_or(Refusal::BadKey)?;
    if bundle.len() > MAX_BUNDLE {
        return Err(Refusal::Malformed);
    }
    let bundle: Bundle = serde_json::from_slice(bundle).map_err(|_| Refusal::Malformed)?;
    let e = bundle.dsse_envelope;
    let [signed] = e.signatures.as_slice() else { return Err(Refusal::Malformed) };
    if e.payload_type != PAYLOAD_TYPE {
        return Err(Refusal::Malformed);
    }
    let payload = STANDARD.decode(&e.payload).map_err(|_| Refusal::Malformed)?;
    let sig = STANDARD.decode(&signed.sig).map_err(|_| Refusal::Malformed)?;
    let sig = Signature::from_slice(&sig).map_err(|_| Refusal::Malformed)?;
    key.verify_strict(&signed_bytes(&e.payload_type, &payload), &sig).map_err(|_| Refusal::WrongSigner)?;

    let s: Statement = serde_json::from_slice(&payload).map_err(|_| Refusal::Malformed)?;
    if s.kind != STATEMENT || s.predicate_type != PREDICATE {
        return Err(Refusal::Malformed);
    }
    if project.is_empty() || s.predicate.project != project {
        return Err(Refusal::WrongProject);
    }
    Ok(payload)
}

/// # Safety
/// `p` points to `n` readable bytes, or `n` is 0.
unsafe fn bytes<'a>(p: *const u8, n: usize) -> &'a [u8] {
    if n == 0 || p.is_null() { &[] } else { unsafe { core::slice::from_raw_parts(p, n) } }
}

/// `open` for C. Returns 0 and writes the statement to `out` and its size to `len`, or returns a `Refusal`.
///
/// # Safety
/// Each pointer points to as many bytes as the size after it says, `out` to writable ones, and `len` to a `size_t`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn blood_updater_open(
    bundle: *const u8, bundle_n: usize, key: *const u8, key_n: usize, project: *const u8, project_n: usize,
    out: *mut u8, cap: usize, len: *mut usize,
) -> i32 {
    let (bundle, key, project) = unsafe { (bytes(bundle, bundle_n), bytes(key, key_n), bytes(project, project_n)) };
    unsafe { *len = 0 };
    let Ok(key) = core::str::from_utf8(key) else { return Refusal::BadKey as i32 };
    let Ok(project) = core::str::from_utf8(project) else { return Refusal::WrongProject as i32 };
    match open(bundle, key, project) {
        Err(why) => why as i32,
        Ok(payload) => {
            unsafe { *len = payload.len() };
            if payload.len() > cap || out.is_null() {
                return Refusal::TooSmall as i32;
            }
            unsafe { core::ptr::copy_nonoverlapping(payload.as_ptr(), out, payload.len()) };
            0
        }
    }
}

// Without Rust's standard library: it would be most of the size, and could clash with another Rust library in the app.
#[cfg(all(feature = "embedded", not(test)))]
mod embedded {
    use core::alloc::{GlobalAlloc, Layout};

    unsafe extern "C" {
        fn malloc(n: usize) -> *mut u8;
        fn free(p: *mut u8);
        fn realloc(p: *mut u8, n: usize) -> *mut u8;
        fn abort() -> !;
    }

    struct System;

    // macOS aligns what malloc returns to 16 bytes, and nothing here asks for more.
    const ALIGN: usize = 16;

    unsafe impl GlobalAlloc for System {
        unsafe fn alloc(&self, l: Layout) -> *mut u8 {
            if l.align() > ALIGN { core::ptr::null_mut() } else { unsafe { malloc(l.size()) } }
        }
        unsafe fn dealloc(&self, p: *mut u8, _: Layout) {
            unsafe { free(p) }
        }
        unsafe fn realloc(&self, p: *mut u8, _: Layout, n: usize) -> *mut u8 {
            unsafe { realloc(p, n) }
        }
    }

    #[global_allocator]
    static SYSTEM: System = System;

    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo) -> ! {
        unsafe { abort() }
    }
}

#[cfg(test)]
mod tests;
