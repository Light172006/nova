use crate::protocol::{authenticate, invalid, read, valid, write};
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    fs::File,
    io,
    sync::{
        mpsc::{self, Receiver, SyncSender, TryRecvError},
        Arc, Mutex,
    },
    thread,
    time::{Duration, Instant},
};
use uuid::Uuid;

#[derive(Default)]
struct Public {
    session: Option<String>,
    phase: &'static str,
    snapshot: Option<Value>,
    refresh: bool,
    probe: bool,
    active: bool,
}

#[derive(Clone, Default)]
pub struct Bridge(Arc<Mutex<Public>>);

impl Bridge {
    pub fn refresh(&self) {
        let mut state = self.0.lock().unwrap();
        if state.phase == "error" {
            return;
        }
        state.refresh = true;
        state.snapshot = None;
    }
    pub fn status(&self, session: Option<&str>) -> Result<Value, &'static str> {
        let mut state = self.0.lock().unwrap();
        if session.is_some() && state.session.as_deref() != session {
            return Err("stale");
        }
        // Coalesce status reads onto the native heartbeat lane. Return only
        // the most recent authoritative projection without blocking WebView.
        state.probe = true;
        Ok(state.snapshot.clone().unwrap_or_else(
            || json!({"phase":if state.phase.is_empty(){"booting"}else{state.phase}}),
        ))
    }
    pub fn fault(&self) {
        let mut state = self.0.lock().unwrap();
        let uncertain = state.active
            || state
                .snapshot
                .as_ref()
                .is_some_and(|v| v["activeTurn"].is_string() || v["outcome"] == "unknown");
        *state = Public {
            phase: "error",
            snapshot: Some(json!({"phase":"error","outcome":if uncertain{"unknown"}else{"none"}})),
            ..Default::default()
        };
    }
}

pub fn trusted(label: &str, url: &tauri::Url) -> bool {
    label == "main"
        && matches!(
            url.as_str(),
            "http://tauri.localhost/" | "http://tauri.localhost/index.html"
        )
}

#[tauri::command]
pub fn runtime_snapshot(
    window: tauri::WebviewWindow,
    request: tauri::ipc::Request<'_>,
    bridge: tauri::State<'_, Bridge>,
) -> Result<Value, &'static str> {
    if !trusted(window.label(), &window.url().map_err(|_| "invalid_origin")?) {
        return Err("invalid_origin");
    }
    let tauri::ipc::InvokeBody::Json(body) = request.body() else {
        return Err("invalid_request");
    };
    view_request(&bridge, body)
}

fn view_request(bridge: &Bridge, body: &Value) -> Result<Value, &'static str> {
    // First read discovers the current epoch. All subsequent reads may pin it.
    if body == &json!({"version":1}) {
        return bridge.status(None);
    }
    let session = body["sessionId"].as_str().ok_or("invalid_request")?;
    if body != &json!({"version":1,"sessionId":session}) {
        return Err("invalid_request");
    }
    bridge.status(Some(session))
}

enum Input {
    Authenticated,
    Record(Value),
    Fault,
}

fn id() -> String {
    Uuid::new_v4().to_string()
}

#[derive(Default)]
struct Events {
    sequence: u64,
    active: Option<String>,
    chunk: u64,
    finalized: bool,
    gap: bool,
}

impl Events {
    fn apply(&mut self, v: &Value) -> io::Result<bool> {
        let seq = v["sequence"].as_u64().ok_or_else(invalid)?;
        if seq <= self.sequence {
            return Ok(false);
        }
        let p = &v["payload"];
        if v["name"] == "runtime.snapshot" {
            self.active = p["activeTurn"].as_str().map(str::to_owned);
            self.chunk = p["nextChunk"].as_u64().unwrap_or(0);
            self.finalized = p.get("visible").is_some();
            self.gap = false;
        } else {
            if self.gap || seq != self.sequence + 1 {
                self.gap = true;
                return Ok(false);
            }
            if let Some(tid) = v["turnId"].as_str() {
                if Some(tid) != self.active.as_deref() {
                    return Err(invalid());
                }
            }
            match v["name"].as_str().unwrap() {
                "reply.delta" if !self.finalized && p["index"] == self.chunk => self.chunk += 1,
                "reply.final" if !self.finalized => self.finalized = true,
                "reply.delta" | "reply.final" | "runtime.fault" => return Err(invalid()),
                "turn.ended" => self.active = None,
                _ => {}
            }
        }
        self.sequence = seq;
        Ok(true)
    }
}

pub struct Link {
    bridge: Bridge,
    session: String,
    input: Receiver<Input>,
    control: SyncSender<Value>,
    pending: HashMap<String, Value>,
    authenticated: bool,
    events: Events,
    last_snapshot: Instant,
    next_probe: Instant,
    pub ready: bool,
    pub checked: bool,
    smoke: bool,
    refreshing: bool,
}

impl Link {
    pub fn start(
        mut boot: File,
        mut reader: File,
        mut writer: File,
        bridge: Bridge,
        smoke: bool,
    ) -> Self {
        let (tx, input) = mpsc::sync_channel(32);
        // Only native control records and one optional synthetic submit use this lane.
        let (control, out) = mpsc::sync_channel(8);
        let session = id();
        let expected = session.clone();
        thread::spawn(move || {
            let receive = || -> io::Result<()> {
                authenticate(&mut boot, &mut reader, &mut writer, &expected)?;
                drop(boot);
                // The first authenticated boot snapshot acknowledges the host proof.
                let first = read(&mut reader)?;
                if !valid(&first)
                    || first["sessionId"] != expected
                    || first["name"] != "runtime.snapshot"
                    || first["sequence"] != 1
                    || first["payload"]["phase"] != "booting"
                {
                    return Err(invalid());
                }
                tx.try_send(Input::Authenticated).map_err(|_| invalid())?;
                tx.try_send(Input::Record(first)).map_err(|_| invalid())?;
                let fault = tx.clone();
                thread::spawn(move || {
                    for v in out {
                        if write(&mut writer, &v).is_err() {
                            let _ = fault.try_send(Input::Fault);
                            break;
                        }
                    }
                });
                loop {
                    let record = read(&mut reader)?;
                    if !valid(&record)
                        || record["sessionId"] != expected
                        || record["kind"] == "command"
                    {
                        return Err(invalid());
                    }
                    tx.try_send(Input::Record(record)).map_err(|_| invalid())?;
                }
            };
            let _ = receive();
            let _ = tx.send(Input::Fault);
        });
        let now = Instant::now();
        Self {
            bridge,
            session,
            input,
            control,
            pending: HashMap::new(),
            authenticated: false,
            events: Events::default(),
            last_snapshot: now,
            next_probe: now,
            ready: false,
            checked: false,
            smoke,
            refreshing: false,
        }
    }

    fn send(&mut self, name: &str, payload: Value) -> io::Result<()> {
        let key = id();
        let mut record = json!({"version":1,"kind":"command","id":key,"name":name,"payload":payload,"sessionId":self.session});
        if name == "submit" {
            record["turnId"] = json!(id())
        }
        if !valid(&record) || self.pending.len() >= 8 {
            return Err(invalid());
        }
        self.pending.insert(key, record.clone());
        self.control.try_send(record).map_err(|_| invalid())
    }

    pub fn authenticated(&self) -> bool {
        self.authenticated
    }

    pub fn shutdown(&mut self) {
        if self.authenticated {
            let _ = self.send("shutdown", json!({}));
        }
    }

    fn handle(&mut self, v: Value) -> io::Result<()> {
        if v["kind"] == "response" {
            let request = self
                .pending
                .remove(v["requestId"].as_str().unwrap())
                .ok_or_else(invalid)?;
            if request["turnId"] != v["turnId"] || v["name"] != "accepted" {
                return Err(invalid());
            }
            if request["name"] == "submit" {
                self.bridge.0.lock().unwrap().active = true;
                self.events.active = v["turnId"].as_str().map(str::to_owned);
                self.events.chunk = 0;
                self.events.finalized = false;
            }
            if request["payload"]["refresh"] == true {
                self.refreshing = false
            }
            return Ok(());
        }
        let gap = self.events.gap;
        if !self.events.apply(&v)? {
            if !gap && self.events.gap {
                self.next_probe = Instant::now()
            }
            return Ok(());
        }
        let p = &v["payload"];
        if v["name"] == "runtime.snapshot" {
            self.last_snapshot = Instant::now();
            if p["phase"] == "idle" {
                self.ready = true
            }
        }
        {
            let mut public = self.bridge.0.lock().unwrap();
            public.active = self.events.active.is_some();
            if !public.refresh && !self.refreshing {
                if v["name"] == "runtime.snapshot" {
                    public.session = Some(self.session.clone());
                    public.snapshot = Some(
                        json!({"sessionId":self.session,"phase":p["phase"],"activeTurn":p["activeTurn"],"outcome":p["lastTurn"]["outcome"]}),
                    );
                } else if let Some(view) = public.snapshot.as_mut() {
                    if v["name"] == "phase.changed" {
                        view["phase"] = p["phase"].clone();
                        view["activeTurn"] = v["turnId"].clone()
                    }
                    if v["name"] == "turn.ended" {
                        view["activeTurn"] = Value::Null;
                        view["phase"] = json!("idle");
                        view["outcome"] = p["outcome"].clone()
                    }
                }
            }
        }
        if v["name"] == "turn.ended" && p["outcome"] == "completed" && self.events.finalized {
            self.checked = true;
        }
        if self.ready && self.smoke {
            self.smoke = false;
            self.send(
                "submit",
                json!({"text":"/date","mode":"auto","origin":"desktop"}),
            )?;
        }
        Ok(())
    }

    pub fn tick(&mut self, start: Instant) -> io::Result<()> {
        if !self.authenticated && start.elapsed() >= Duration::from_secs(10) {
            return Err(invalid());
        }
        for _ in 0..32 {
            match self.input.try_recv() {
                Ok(Input::Authenticated) => {
                    self.authenticated = true;
                    self.last_snapshot = Instant::now()
                }
                Ok(Input::Record(v)) => self.handle(v)?,
                Err(TryRecvError::Empty) => break,
                _ => return Err(invalid()),
            }
        }
        if !self.authenticated {
            return Ok(());
        }
        let age = self.last_snapshot.elapsed();
        if age >= Duration::from_secs(8) {
            return Err(invalid());
        }
        let (refresh, probe) = {
            let mut public = self.bridge.0.lock().unwrap();
            if age >= Duration::from_secs(6) {
                if let Some(view) = public.snapshot.as_mut() {
                    view["degraded"] = json!(true)
                }
            }
            (
                std::mem::take(&mut public.refresh),
                std::mem::take(&mut public.probe),
            )
        };
        let now = Instant::now();
        if refresh
            || now >= self.next_probe
            || (probe && now + Duration::from_secs(1) >= self.next_probe && self.pending.is_empty())
        {
            self.refreshing |= refresh;
            self.send("snapshot", json!({"refresh":refresh}))?;
            self.next_probe = Instant::now() + Duration::from_secs(2);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn packaged_main_only() {
        let local = tauri::Url::parse("http://tauri.localhost/").unwrap();
        assert!(trusted("main", &local));
        assert!(!trusted("popup", &local));
        for u in [
            "https://example.org",
            "http://tauri.localhost.example.org",
            "http://tauri.localhost:1420",
            "http://127.0.0.1:1420",
            "http://tauri.localhost/other",
        ] {
            assert!(!trusted("main", &tauri::Url::parse(u).unwrap()))
        }
        let bridge = Bridge::default();
        for body in [
            json!({"version":2}),
            json!({"version":1,"sessionId":id()}),
            json!({"version":1,"origin":"native"}),
            json!({"version":1,"name":"approval.decide"}),
        ] {
            assert!(view_request(&bridge, &body).is_err());
        }
    }
    #[test]
    fn sequence_gap_requires_recovery_and_stale_turns_are_rejected() {
        let mut events = Events::default();
        let snap = json!({"sequence":1,"name":"runtime.snapshot","payload":{"activeTurn":"A"}});
        assert!(events.apply(&snap).unwrap());
        assert!(!events.apply(&snap).unwrap());
        let delta =
            |s, n| json!({"sequence":s,"name":"reply.delta","turnId":"A","payload":{"index":n}});
        assert!(events.apply(&delta(2, 0)).unwrap());
        assert!(!events.apply(&delta(4, 2)).unwrap());
        assert!(events.gap);
        assert!(!events.apply(&delta(3, 1)).unwrap());
        assert!(events.apply(&json!({"sequence":5,"name":"runtime.snapshot","payload":{"activeTurn":"A","nextChunk":3}})).unwrap());
        assert!(events.apply(&delta(6, 4)).is_err());
        assert!(events.apply(&delta(6, 3)).unwrap());
        assert!(events
            .apply(&json!({"sequence":7,"name":"turn.ended","turnId":"A"}))
            .unwrap());
        assert!(events.apply(&delta(8, 4)).is_err());
    }

    #[test]
    fn refresh_erases_projection_and_fault_forgets_session() {
        let bridge = Bridge::default();
        let session = id();
        let mut state = bridge.0.lock().unwrap();
        state.session = Some(session.clone());
        state.snapshot = Some(json!({"phase":"thinking","activeTurn":id()}));
        drop(state);
        bridge.fault();
        assert!(bridge.status(Some(&session)).is_err());
        assert_eq!(bridge.status(None).unwrap()["outcome"], "unknown");
        bridge.refresh();
        assert_eq!(bridge.status(None).unwrap()["phase"], "error");
    }
}
