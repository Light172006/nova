use hmac::{Hmac, KeyInit, Mac};
use serde::{
    de::{self, MapAccess, SeqAccess, Visitor},
    Deserialize, Deserializer,
};
use serde_json::{json, Value};
use sha2::Sha256;
use std::{
    fmt,
    io::{self, Read, Write},
    sync::LazyLock,
};
use time::{format_description::well_known::Rfc3339, OffsetDateTime};

pub const MAX: usize = 1 << 20;
static SPEC: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../protocol/v1.json")).unwrap());

pub fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "Invalid worker record")
}

fn fields(rule: &Value, v: &Value) -> bool {
    let (Some(obj), Some(schema)) = (v.as_object(), rule.as_object()) else {
        return false;
    };
    obj.keys().all(|k| {
        !k.ends_with('?') && (schema.contains_key(k) || schema.contains_key(&format!("{k}?")))
    }) && schema
        .iter()
        .all(|(key, t)| match obj.get(key.trim_end_matches('?')) {
            None => key.ends_with('?'),
            Some(item) => matches(t, item),
        })
}

fn matches(rule: &Value, v: &Value) -> bool {
    if let Some(choices) = rule.as_array() {
        return choices.contains(v);
    }
    if rule.is_object() {
        return if let Some(item) = rule.get("items") {
            v.as_array().is_some_and(|a| {
                let n = a.len() as u64;
                n >= rule["min"].as_u64().unwrap_or(0)
                    && n <= rule["max"].as_u64().unwrap()
                    && a.iter().all(|x| matches(item, x))
            })
        } else {
            fields(rule, v)
        };
    }
    let Some(name) = rule.as_str() else {
        return false;
    };
    if let Some(t) = SPEC["types"].get(name) {
        return matches(t, v);
    }
    if name == "bool" {
        return v.is_boolean();
    }
    if let Some(range) = SPEC["numbers"].get(name) {
        if name == "ratio" {
            return v.as_f64().is_some_and(|n| (0.0..=1.0).contains(&n));
        }
        return v
            .as_u64()
            .is_some_and(|n| range[0].as_u64().unwrap() <= n && n <= range[1].as_u64().unwrap());
    }
    let Some(s) = v.as_str() else { return false };
    if let Some(limit) = SPEC["limits"][name].as_u64() {
        return !s.is_empty()
            && s.len() <= limit as usize
            && !s.contains('\0')
            && (name != "id"
                || s.bytes()
                    .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-'));
    }
    match name {
        "uuid" => uuid::Uuid::parse_str(s).is_ok_and(|id| id.to_string() == s),
        "utc" => {
            s.len() == 20
                && s.as_bytes()[10] == b'T'
                && s.ends_with('Z')
                && !s.starts_with("0000")
                && s.as_bytes()[16] == b':'
                && s.as_bytes()[17] < b'6'
                && OffsetDateTime::parse(s, &Rfc3339).is_ok()
        }
        "date" => s.len() == 10 && matches(&json!("utc"), &json!(format!("{s}T00:00:00Z"))),
        _ => false,
    }
}

pub fn valid(v: &Value) -> bool {
    let (Some(kind), Some(name)) = (v["kind"].as_str(), v["name"].as_str()) else {
        return false;
    };
    let Some(extra) = SPEC["kinds"].get(kind) else {
        return false;
    };
    let Some(payload) = SPEC[kind].get(name) else {
        return false;
    };
    let mut schema = SPEC["common"].clone();
    schema
        .as_object_mut()
        .unwrap()
        .extend(extra.as_object().unwrap().clone());
    schema["kind"] = json!([kind]);
    schema["name"] = json!([name]);
    schema["payload"] = payload.clone();
    if SPEC["turn"].as_array().unwrap().contains(&v["name"]) {
        schema["turnId"] = json!("uuid")
    }
    fields(&schema, v)
        && match name {
            "runtime.snapshot" => v["sequence"] == v["payload"]["lastSequence"],
            "approval.required" => v["payload"]["page"].as_u64() < v["payload"]["pages"].as_u64(),
            _ => true,
        }
}

// serde_json::Value normally accepts duplicate object keys. Reject them even in payloads.
struct Unique(Value);
impl<'de> Deserialize<'de> for Unique {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct Strict;
        impl<'de> Visitor<'de> for Strict {
            type Value = Unique;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                write!(f, "a v1 value")
            }
            fn visit_str<E: de::Error>(self, s: &str) -> Result<Unique, E> {
                Ok(Unique(s.into()))
            }
            fn visit_bool<E: de::Error>(self, b: bool) -> Result<Unique, E> {
                Ok(Unique(b.into()))
            }
            fn visit_u64<E: de::Error>(self, n: u64) -> Result<Unique, E> {
                Ok(Unique(n.into()))
            }
            fn visit_f64<E: de::Error>(self, n: f64) -> Result<Unique, E> {
                Ok(Unique(n.into()))
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Unique, A::Error> {
                let mut a = Vec::new();
                while let Some(Unique(item)) = seq.next_element()? {
                    a.push(item)
                }
                Ok(Unique(Value::Array(a)))
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Unique, A::Error> {
                let mut obj = serde_json::Map::new();
                while let Some((key, Unique(value))) = map.next_entry::<String, Unique>()? {
                    if obj.insert(key, value).is_some() {
                        return Err(de::Error::custom("duplicate field"));
                    }
                }
                Ok(Unique(Value::Object(obj)))
            }
        }
        d.deserialize_any(Strict)
    }
}

pub fn read(r: &mut impl Read) -> io::Result<Value> {
    let mut head = [0; 4];
    r.read_exact(&mut head)?;
    let n = u32::from_be_bytes(head) as usize;
    if !(1..=MAX).contains(&n) {
        return Err(invalid());
    }
    let mut bytes = vec![0; n];
    r.read_exact(&mut bytes)?;
    serde_json::from_slice::<Unique>(&bytes)
        .map(|u| u.0)
        .map_err(|_| invalid())
}
pub fn write(w: &mut impl Write, v: &Value) -> io::Result<()> {
    let data = serde_json::to_vec(v)?;
    if data.len() > MAX {
        return Err(invalid());
    }
    w.write_all(&(data.len() as u32).to_be_bytes())?;
    w.write_all(&data)?;
    w.flush()
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn decode(v: &Value) -> io::Result<[u8; 32]> {
    let s = v
        .as_str()
        .filter(|s| {
            s.len() == 64
                && s.bytes()
                    .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        })
        .ok_or_else(invalid)?;
    let mut bytes = [0; 32];
    for (i, b) in bytes.iter_mut().enumerate() {
        *b = u8::from_str_radix(&s[i * 2..i * 2 + 2], 16).map_err(|_| invalid())?
    }
    Ok(bytes)
}

pub fn authenticate(
    boot: &mut impl Write,
    r: &mut impl Read,
    w: &mut impl Write,
    session: &str,
) -> io::Result<()> {
    let mut secret = [0; 32];
    let mut challenge = [0; 32];
    getrandom::fill(&mut secret).map_err(|_| invalid())?;
    getrandom::fill(&mut challenge).map_err(|_| invalid())?;
    boot.write_all(&secret)?;
    let host = hex(&challenge);
    write(w, &json!({"version":1,"sessionId":session,"host":host}))?;
    let answer = read(r)?;
    if answer.as_object().map(|o| o.len()) != Some(5)
        || answer["version"] != 1
        || answer["sessionId"] != session
        || answer["host"] != host
    {
        return Err(invalid());
    }
    let worker = hex(&decode(&answer["worker"])?);
    if worker == host {
        return Err(invalid());
    }
    let proof = |role: &str| {
        let mut mac = Hmac::<Sha256>::new_from_slice(&secret).expect("fixed key size");
        mac.update(format!("NOVA/1/{role}/{session}/{host}/{worker}").as_bytes());
        mac
    };
    proof("worker")
        .verify_slice(&decode(&answer["mac"])?)
        .map_err(|_| invalid())?;
    let mac = hex(&proof("host").finalize().into_bytes());
    write(w, &json!({"version":1,"sessionId":session,"mac":mac}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    struct Partial(Cursor<Vec<u8>>);
    impl Read for Partial {
        fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
            let n = b.len().min(2);
            self.0.read(&mut b[..n])
        }
    }
    impl Write for Partial {
        fn write(&mut self, b: &[u8]) -> io::Result<usize> {
            self.0.write(&b[..b.len().min(3)])
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
    #[test]
    fn shared_contract() {
        let examples: Value =
            serde_json::from_str(include_str!("../../protocol/fixtures.json")).unwrap();
        for key in ["valid", "invalid"] {
            for v in examples[key].as_array().unwrap() {
                assert_eq!(valid(v), key == "valid", "{}", v["name"]);
                if key == "valid" {
                    let mut stream = Partial(Cursor::new(Vec::new()));
                    write(&mut stream, v).unwrap();
                    stream.0.set_position(0);
                    assert_eq!(&read(&mut stream).unwrap(), v);
                }
            }
        }
    }
    #[test]
    fn invalid_frames() {
        for mut b in [
            b"".as_slice(),
            b"\x00\x10\x00\x01",
            b"\0\0\0\x01\xff",
            b"\0\0\0\x03{}",
            b"\0\0\0\x01{",
            b"\0\0\0\x0d{\"a\":1,\"a\":1}",
        ] {
            assert!(read(&mut b).is_err());
        }
    }
}
