use std::ffi::{CStr, c_char};
use base64::{Engine, engine::general_purpose::STANDARD as B};
use sha2::{Digest, Sha256};
#[derive(serde::Deserialize)] #[serde(rename_all = "camelCase")] struct Bundle { dsse_envelope: Env }
#[derive(serde::Deserialize)] #[serde(rename_all = "camelCase")] struct Env { payload: String, payload_type: String, signatures: Vec<Sig> }
#[derive(serde::Deserialize)] struct Sig { sig: String }
#[derive(serde::Deserialize)] #[serde(rename_all = "camelCase")] struct Stmt { predicate_type: String, subject: Vec<Sub>, predicate: Pred }
#[derive(serde::Deserialize)] struct Sub { name: String, digest: Dig }
#[derive(serde::Deserialize)] struct Dig { sha256: String }
#[derive(serde::Deserialize)] struct Pred { project: String, version: String }
fn s<'a>(p: *const c_char) -> &'a str { unsafe { CStr::from_ptr(p) }.to_str().unwrap_or("") }
fn go(b: &str, k: &str, f: &str, project: &str, version: &str) -> Option<()> {
    let k = std::fs::read_to_string(k).ok()?; let raw = B.decode(k.lines().nth(1)?).ok()?;
    if raw.len() != 42 || &raw[..2] != b"Ed" { return None }
    let key = ed25519_dalek::VerifyingKey::from_bytes(raw[10..].try_into().ok()?).ok()?;
    let b: Bundle = serde_json::from_slice(&std::fs::read(b).ok()?).ok()?;
    let e = b.dsse_envelope; let body = B.decode(e.payload).ok()?;
    if e.payload_type != "application/vnd.in-toto+json" || e.signatures.len() != 1 { return None }
    let mut m = format!("DSSEv1 {} {} {} ", e.payload_type.len(), e.payload_type, body.len()).into_bytes(); m.extend(&body);
    let sig = ed25519_dalek::Signature::from_slice(&B.decode(&e.signatures[0].sig).ok()?).ok()?;
    key.verify_strict(&m, &sig).ok()?;
    let st: Stmt = serde_json::from_slice(&body).ok()?;
    if st.predicate_type != "https://packslip.dev/release/v1" || st.predicate.project != project || st.predicate.version != version { return None }
    let name = f.rsplit('/').next()?; let hex: String = Sha256::digest(std::fs::read(f).ok()?).iter().map(|x| format!("{x:02x}")).collect();
    st.subject.iter().any(|x| x.name == name && x.digest.sha256 == hex).then_some(())
}
#[unsafe(no_mangle)] pub extern "C" fn check(b: *const c_char, k: *const c_char, f: *const c_char, p: *const c_char, v: *const c_char) -> i32 { go(s(b), s(k), s(f), s(p), s(v)).is_none() as i32 }
