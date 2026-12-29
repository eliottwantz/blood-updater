use super::*;
use alloc::string::ToString;
use ed25519_dalek::{Signer, SigningKey};

const PROJECT: &str = "github.com/someone/App";

fn signer(seed: u8) -> SigningKey {
    SigningKey::from_bytes(&[seed; 32])
}

fn public(k: &SigningKey) -> String {
    let mut raw = b"Ed12345678".to_vec();
    raw.extend_from_slice(k.verifying_key().as_bytes());
    alloc::format!("untrusted comment: a test key\n{}\n", STANDARD.encode(raw))
}

fn statement(project: &str) -> String {
    alloc::format!(r#"{{"_type":"{STATEMENT}","predicateType":"{PREDICATE}","predicate":{{"project":"{project}","version":"1.2.3"}}}}"#)
}

fn bundle_of(kind: &str, payload: &str, sigs: &[String]) -> String {
    let sigs: Vec<String> = sigs.iter().map(|s| alloc::format!(r#"{{"sig":"{s}"}}"#)).collect();
    alloc::format!(r#"{{"dsseEnvelope":{{"payload":"{}","payloadType":"{kind}","signatures":[{}]}}}}"#, STANDARD.encode(payload), sigs.join(","))
}

fn sign(k: &SigningKey, kind: &str, payload: &str) -> String {
    STANDARD.encode(k.sign(&signed_bytes(kind, payload.as_bytes())).to_bytes())
}

fn signed(k: &SigningKey, payload: &str) -> String {
    bundle_of(PAYLOAD_TYPE, payload, &[sign(k, PAYLOAD_TYPE, payload)])
}

#[test]
fn gives_back_what_was_signed() {
    let k = signer(1);
    let s = statement(PROJECT);
    assert_eq!(open(signed(&k, &s).as_bytes(), &public(&k), PROJECT), Ok(s.clone().into_bytes()));
    let line = public(&k).lines().nth(1).unwrap().to_string();
    assert_eq!(open(signed(&k, &s).as_bytes(), &line, PROJECT), Ok(s.into_bytes()));
}

#[test]
fn refuses_another_key() {
    assert_eq!(open(signed(&signer(2), &statement(PROJECT)).as_bytes(), &public(&signer(1)), PROJECT), Err(Refusal::WrongSigner));
}

#[test]
fn refuses_another_project() {
    let k = signer(1);
    let b = signed(&k, &statement("github.com/someone/Other"));
    assert_eq!(open(b.as_bytes(), &public(&k), PROJECT), Err(Refusal::WrongProject));
    assert_eq!(open(signed(&k, &statement("")).as_bytes(), &public(&k), ""), Err(Refusal::WrongProject));
}

#[test]
fn refuses_a_changed_statement() {
    let k = signer(1);
    let sig = sign(&k, PAYLOAD_TYPE, &statement(PROJECT));
    let b = bundle_of(PAYLOAD_TYPE, &statement(PROJECT).replace("1.2.3", "9.9.9"), &[sig]);
    assert_eq!(open(b.as_bytes(), &public(&k), PROJECT), Err(Refusal::WrongSigner));
}

#[test]
fn refuses_a_signature_over_the_bare_statement() {
    let k = signer(1);
    let s = statement(PROJECT);
    let b = bundle_of(PAYLOAD_TYPE, &s, &[STANDARD.encode(k.sign(s.as_bytes()).to_bytes())]);
    assert_eq!(open(b.as_bytes(), &public(&k), PROJECT), Err(Refusal::WrongSigner));
}

#[test]
fn refuses_other_shapes() {
    let k = signer(1);
    let s = statement(PROJECT);
    let good = sign(&k, PAYLOAD_TYPE, &s);
    let other = statement(PROJECT).replace("release/v1", "release-list/v1");
    let cases = [
        String::new(),
        "{}".to_string(),
        bundle_of(PAYLOAD_TYPE, &s, &[]),
        bundle_of(PAYLOAD_TYPE, &s, &[good.clone(), good.clone()]),
        bundle_of(PAYLOAD_TYPE, &s, &["AAAA".to_string()]),
        bundle_of("text/plain", &s, &[sign(&k, "text/plain", &s)]),
        signed(&k, &other),
        signed(&k, "not json"),
        signed(&k, &s)[..200].to_string(),
        " ".repeat(MAX_BUNDLE + 1),
    ];
    for b in cases {
        assert_eq!(open(b.as_bytes(), &public(&k), PROJECT), Err(Refusal::Malformed), "{b:.80}");
    }
}

#[test]
fn refuses_bad_keys() {
    let b = signed(&signer(1), &statement(PROJECT));
    let weak = STANDARD.encode([b"Ed12345678".as_slice(), &[1], &[0; 31]].concat());
    for key in ["", "nonsense", "AAAA", &weak] {
        assert_eq!(open(b.as_bytes(), key, PROJECT), Err(Refusal::BadKey), "{key}");
    }
}

#[test]
fn never_panics_on_any_cut_or_flip() {
    let k = signer(1);
    let b = signed(&k, &statement(PROJECT)).into_bytes();
    for i in 0..b.len() {
        assert!(open(&b[..i], &public(&k), PROJECT).is_err());
        let mut c = b.clone();
        c[i] ^= 1;
        // A flip can only pass where it doesn't change what's signed.
        if let Ok(p) = open(&c, &public(&k), PROJECT) {
            assert_eq!(p, statement(PROJECT).into_bytes());
        }
    }
}

/// What packslip itself wrote, so that this can't drift from it.
#[test]
fn reads_what_packslip_writes() {
    let b = include_bytes!("../testdata/packslip.sigstore.json");
    let key = include_str!("../testdata/key.pub");
    let p = open(b, key, "github.com/eliottwantz/Dummy").unwrap();
    assert!(core::str::from_utf8(&p).unwrap().contains("develiott.com/updater"));
}

#[test]
fn says_how_much_room_it_needs() {
    let k = signer(1);
    let (s, key) = (statement(PROJECT), public(&k));
    let b = signed(&k, &s);
    let mut out = [0u8; 1000];
    let mut len = 0usize;
    let mut call = |cap: usize| {
        let r = unsafe { blood_updater_open(b.as_ptr(), b.len(), key.as_ptr(), key.len(), PROJECT.as_ptr(), PROJECT.len(), out.as_mut_ptr(), cap, &mut len) };
        (r, len)
    };
    assert_eq!(call(3), (Refusal::TooSmall as i32, s.len()));
    assert_eq!(call(1000), (0, s.len()));
    assert_eq!(&out[..s.len()], s.as_bytes());
}
