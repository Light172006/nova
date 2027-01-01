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
    synthetic: bool,
    revision: u64,
    interrupted: bool,
    desynced: bool,
    mutation: Option<Mutation>,
    mutating: bool,
    approval: Option<Value>,
    can_restart: bool,
    restart_requested: bool,
}

type Reply = SyncSender<Result<Value, &'static str>>;

struct Mutation {
    name: &'static str,
    payload: Value,
    turn: String,
    reply: Reply,
}

impl Public {
    fn view(&self) -> Value {
        let mut view = self.snapshot.clone().unwrap_or_else(
            || json!({"phase": if self.phase.is_empty() { "booting" } else { self.phase }}),
        );
        view["revision"] = json!(self.revision);
        if self.synthetic {
            view["synthetic"] = json!(true);
            if self.can_restart {
                view["canRestart"] = json!(true);
            }
            if self.interrupted && view["outcome"].is_null() {
                view["outcome"] = json!("unknown");
            }
        }
        view
    }
}

#[derive(Clone, Default)]
pub struct Bridge(Arc<Mutex<Public>>);

impl Bridge {
    pub fn new(synthetic: bool) -> Self {
        Self(Arc::new(Mutex::new(Public {
            synthetic,
            ..Default::default()
        })))
    }

    pub fn synthetic(&self) -> bool {
        self.0.lock().unwrap().synthetic
    }

    pub fn refresh(&self) {
        let mut state = self.0.lock().unwrap();
        if state.phase == "error" {
            return;
        }
        state.refresh = true;
        state.snapshot = None;
        state.approval = None;
        state.revision += 1;
        if let Some(mutation) = state.mutation.take() {
            state.mutating = false;
            let _ = mutation.reply.try_send(Err("stale"));
        }
    }
    pub fn status(&self, session: Option<&str>) -> Result<Value, &'static str> {
        let mut state = self.0.lock().unwrap();
        if session.is_some() && state.session.as_deref() != session {
            return Err("stale");
        }
        // Coalesce status reads onto the native heartbeat lane. Return only
        // the most recent authoritative projection without blocking WebView.
        state.probe = true;
        Ok(state.view())
    }
    pub fn fault(&self) {
        let mut state = self.0.lock().unwrap();
        let uncertain = state.active
            || state.mutating
            || state.interrupted
            || state
                .snapshot
                .as_ref()
                .is_some_and(|v| v["activeTurn"].is_string() || v["outcome"] == "unknown");
        if let Some(mutation) = state.mutation.take() {
            let _ = mutation.reply.try_send(Err("worker"));
        }
        *state = Public {
            phase: "error",
            snapshot: Some(json!({"phase":"error","outcome":if uncertain{"unknown"}else{"none"}})),
            interrupted: uncertain,
            synthetic: state.synthetic,
            revision: state.revision + 1,
            ..Default::default()
        };
    }

    pub fn lifecycle(&self, phase: &'static str) {
        let mut state = self.0.lock().unwrap();
        state.phase = phase;
        state.snapshot = None;
        state.revision += 1;
    }

    pub fn offer_restart(&self) {
        let mut state = self.0.lock().unwrap();
        state.can_restart = state.synthetic;
        state.revision += 1;
    }

    pub fn take_restart(&self) -> bool {
        std::mem::take(&mut self.0.lock().unwrap().restart_requested)
    }

    fn restart(&self, body: &Value) -> Result<Value, &'static str> {
        if body != &json!({"version":1,"command":"runtime.retry"}) {
            return Err("invalid_request");
        }
        let mut state = self.0.lock().unwrap();
        if !state.can_restart {
            return Err("not_ready");
        }
        state.can_restart = false;
        state.restart_requested = true;
        state.phase = "reloading";
        state.snapshot = None;
        state.revision += 1;
        Ok(state.view())
    }

    fn request(&self, body: &Value) -> Result<Receiver<Result<Value, &'static str>>, &'static str> {
        let session = body["sessionId"].as_str().ok_or("invalid_request")?;
        let mut state = self.0.lock().unwrap();
        if !state.synthetic {
            return Err("restricted");
        }
        if state.session.as_deref() != Some(session) {
            return Err("stale");
        }
        if state.refresh || state.desynced || state.snapshot.is_none() {
            return Err("not_ready");
        }
        if state.mutating {
            return Err("busy");
        }
        let view = state.snapshot.as_ref().unwrap();
        let active = view["activeTurn"].as_str();
        let (name, payload, turn) = match body["command"].as_str() {
            Some("submit") => {
                let text = body["text"].as_str().ok_or("invalid_request")?;
                if body != &json!({"version":1,"sessionId":session,"command":"submit","text":text})
                    || text.len() > 16384
                    || text.trim().is_empty()
                    || text.contains('\0')
                {
                    return Err("invalid_request");
                }
                let allowed: Vec<String> =
                    serde_json::from_str(include_str!("../../protocol/synthetic-prompts.json"))
                        .expect("valid synthetic prompts");
                let text = text.trim();
                if !allowed.iter().any(|prompt| prompt == text) {
                    return Err("restricted_input");
                }
                if active.is_some() || state.active {
                    return Err("busy");
                }
                if view["canSubmit"] != true || view["degraded"] == true {
                    return Err("not_ready");
                }
                (
                    "submit",
                    json!({"text":text,"mode":if text.starts_with('/') { "auto" } else { "chat" },"origin":"desktop"}),
                    id(),
                )
            }
            Some(command @ ("turn.cancel" | "approval.deny")) => {
                let turn = body["turnId"].as_str().ok_or("invalid_request")?;
                if body != &json!({"version":1,"sessionId":session,"command":command,"turnId":turn})
                {
                    return Err("invalid_request");
                }
                if active != Some(turn) {
                    return Err("stale");
                }
                if command == "turn.cancel" {
                    if view["canCancel"] != true {
                        return Err("stale");
                    }
                    ("turn.cancel", json!({}), turn.to_owned())
                } else {
                    let approval = state.approval.as_ref().ok_or("stale")?;
                    (
                        "approval.decide",
                        json!({"approvalId":approval["approvalId"],"revision":approval["revision"],"decision":"deny"}),
                        turn.to_owned(),
                    )
                }
            }
            _ => return Err("invalid_request"),
        };
        let (reply, receiver) = mpsc::sync_channel(1);
        state.mutation = Some(Mutation {
            name,
            payload,
            turn,
            reply,
        });
        state.mutating = true;
        Ok(receiver)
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

#[tauri::command]
pub async fn runtime_text(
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
    if body["command"] == "runtime.retry" {
        return bridge.restart(body);
    }
    let reply = bridge.request(body)?;
    tauri::async_runtime::spawn_blocking(move || reply.recv_timeout(Duration::from_secs(5)))
        .await
        .map_err(|_| "worker")?
        .map_err(|_| "uncertain")?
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

fn rejection(value: &Value) -> &'static str {
    match value.as_str() {
        Some("busy") => "busy",
        Some("stale") => "stale",
        Some("expired") => "expired",
        Some("not_ready") => "not_ready",
        Some("duplicate") => "duplicate",
        _ => "invalid_request",
    }
}

fn clear(view: &mut Value, keys: &[&str]) {
    if let Some(object) = view.as_object_mut() {
        for key in keys {
            object.remove(*key);
        }
    }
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
                    self.sequence = seq;
                    return Ok(false);
                }
            }
            match v["name"].as_str().unwrap() {
                "reply.delta" if !self.finalized && p["index"] == self.chunk => self.chunk += 1,
                "reply.delta"
                    if !self.finalized && p["index"].as_u64().unwrap_or(0) > self.chunk =>
                {
                    self.gap = true;
                    return Ok(false);
                }
                "reply.final" if !self.finalized => self.finalized = true,
                "reply.delta" | "reply.final" => {
                    self.sequence = seq;
                    return Ok(false);
                }
                "runtime.fault" => return Err(invalid()),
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
    pending: HashMap<String, (Value, Option<Reply>)>,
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
                    tx.send(Input::Record(record)).map_err(|_| invalid())?;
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
        let turn = (name == "submit").then(id);
        self.send_record(name, payload, turn, None)
    }

    fn send_record(
        &mut self,
        name: &str,
        payload: Value,
        turn: Option<String>,
        reply: Option<Reply>,
    ) -> io::Result<()> {
        let key = id();
        let mut record = json!({"version":1,"kind":"command","id":key,"name":name,"payload":payload,"sessionId":self.session});
        if let Some(turn) = turn {
            record["turnId"] = json!(turn)
        }
        if !valid(&record) || self.pending.len() >= 8 {
            return Err(invalid());
        }
        self.pending.insert(key, (record.clone(), reply));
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
            let (request, reply) = self
                .pending
                .remove(v["requestId"].as_str().unwrap())
                .ok_or_else(invalid)?;
            if request["turnId"] != v["turnId"] {
                return Err(invalid());
            }
            let mut public = self.bridge.0.lock().unwrap();
            if reply.is_some() {
                public.mutating = false;
            }
            if v["name"] == "rejected" {
                if let Some(reply) = reply {
                    let _ = reply.try_send(Err(rejection(&v["payload"]["code"])));
                    return Ok(());
                }
                return Err(invalid());
            }
            let synthetic = public.synthetic;
            if request["name"] == "submit" {
                public.active = true;
                public.interrupted = false;
                self.events.active = v["turnId"].as_str().map(str::to_owned);
                self.events.chunk = 0;
                self.events.finalized = false;
                if let Some(view) = public.snapshot.as_mut() {
                    clear(
                        view,
                        &["provisional", "visible", "outcome", "reason", "approval"],
                    );
                    view["phase"] = json!("thinking");
                    view["activeTurn"] = v["turnId"].clone();
                    if synthetic {
                        view["stage"] = json!("routing");
                        view["canCancel"] = json!(true);
                    }
                }
                public.revision += 1;
            } else if matches!(
                request["name"].as_str(),
                Some("turn.cancel" | "approval.decide")
            ) {
                public.approval = None;
                if let Some(view) = public.snapshot.as_mut() {
                    clear(view, &["approval"]);
                    if request["name"] == "turn.cancel" {
                        clear(view, &["provisional"]);
                        view["phase"] = json!("thinking");
                        view["stage"] = json!("stopping");
                        view["canCancel"] = json!(false);
                    }
                }
                public.revision += 1;
            }
            if let Some(reply) = reply {
                let _ = reply.try_send(Ok(public.view()));
            }
            if request["payload"]["refresh"] == true {
                self.refreshing = false
            }
            return Ok(());
        }
        let gap = self.events.gap;
        if !self.events.apply(&v)? {
            if !gap && self.events.gap {
                self.next_probe = Instant::now();
                let mut public = self.bridge.0.lock().unwrap();
                public.desynced = true;
                public.approval = None;
                if let Some(view) = public.snapshot.as_mut() {
                    clear(view, &["provisional", "approval", "canCancel", "canSubmit"]);
                }
                public.revision += 1;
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
                let synthetic = public.synthetic;
                if v["name"] == "runtime.snapshot" {
                    public.session = Some(self.session.clone());
                    public.desynced = false;
                    let mut view = json!({"sessionId":self.session,"phase":p["phase"],"activeTurn":p["activeTurn"]});
                    if !public.active {
                        view["outcome"] = p["lastTurn"]["outcome"].clone();
                    }
                    if synthetic {
                        view["canSubmit"] = json!(p["capabilities"]
                            .as_array()
                            .is_some_and(|caps| caps.iter().any(|cap| cap == "submit")));
                        for key in ["stage", "canCancel", "provisional", "visible"] {
                            if let Some(value) = p.get(key) {
                                view[key] = value.clone();
                            }
                        }
                        if !public.active {
                            if let Some(reason) = p["lastTurn"].get("reason") {
                                view["reason"] = reason.clone();
                            }
                        }
                        public.approval = p.get("approval").cloned().filter(|_| public.active);
                        if let Some(approval) = &public.approval {
                            view["approval"] = approval["category"].clone();
                        }
                    }
                    public.snapshot = Some(view);
                } else if let Some(view) = public.snapshot.as_mut() {
                    match v["name"].as_str().unwrap() {
                        "phase.changed" => {
                            view["phase"] = p["phase"].clone();
                            view["activeTurn"] = v["turnId"].clone();
                            if synthetic {
                                view["stage"] = p["stage"].clone();
                                view["canCancel"] = p["canCancel"].clone();
                                if p["stage"] != "review" {
                                    clear(view, &["approval"]);
                                }
                                if p["stage"] == "stopping" {
                                    clear(view, &["provisional"]);
                                }
                            }
                        }
                        "reply.delta" if synthetic && view["stage"] != "stopping" => {
                            let mut text =
                                view["provisional"].as_str().unwrap_or_default().to_owned();
                            text.push_str(p["text"].as_str().ok_or_else(invalid)?);
                            if text.len() > 131072 {
                                return Err(invalid());
                            }
                            view["provisional"] = json!(text);
                        }
                        "reply.final" if synthetic && view["stage"] != "stopping" => {
                            clear(view, &["provisional"]);
                            view["visible"] = p.clone();
                        }
                        "approval.required"
                            if synthetic && p["page"] == 0 && view["stage"] == "review" =>
                        {
                            view["approval"] = p["category"].clone();
                            public.approval = Some(
                                json!({"approvalId":p["approvalId"],"revision":p["revision"]}),
                            );
                        }
                        "turn.ended" => {
                            clear(view, &["stage", "canCancel", "provisional", "approval"]);
                            view["activeTurn"] = Value::Null;
                            view["phase"] = json!(if p["outcome"] == "failed" {
                                "error"
                            } else {
                                "idle"
                            });
                            view["outcome"] = p["outcome"].clone();
                            if synthetic {
                                if let Some(reason) = p.get("reason") {
                                    view["reason"] = reason.clone();
                                }
                            }
                            public.approval = None;
                        }
                        _ => {}
                    }
                }
                public.revision += 1;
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
        let (refresh, probe, mutation) = {
            let mut public = self.bridge.0.lock().unwrap();
            if age >= Duration::from_secs(6) {
                if let Some(view) = public.snapshot.as_mut() {
                    view["degraded"] = json!(true)
                }
                public.revision += 1;
            }
            (
                std::mem::take(&mut public.refresh),
                std::mem::take(&mut public.probe),
                public.mutation.take(),
            )
        };
        if let Some(Mutation {
            name,
            payload,
            turn,
            reply,
        }) = mutation
        {
            self.send_record(name, payload, Some(turn), Some(reply))?;
        }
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
        assert!(events.apply(&delta(6, 3)).unwrap());
        assert!(!events.apply(&delta(7, 3)).unwrap());
        assert!(!events
            .apply(&json!({"sequence":8,"name":"reply.delta","turnId":"B","payload":{"index":4}}))
            .unwrap());
        assert!(events
            .apply(&json!({"sequence":9,"name":"turn.ended","turnId":"A"}))
            .unwrap());
        assert!(!events.apply(&delta(10, 4)).unwrap());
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

    #[test]
    fn synthetic_gate_validates_origin_data_and_denies_only_current_review() {
        let session = id();
        let turn = id();
        let submit = |text| json!({"version":1,"sessionId":session,"command":"submit","text":text});
        assert!(matches!(
            Bridge::default().request(&submit("/date")),
            Err("restricted")
        ));
        let bridge = Bridge::new(true);
        {
            let mut state = bridge.0.lock().unwrap();
            state.session = Some(session.clone());
            state.snapshot = Some(json!({"phase":"idle","canSubmit":true}));
        }
        assert!(matches!(
            bridge.request(&submit(" ")),
            Err("invalid_request")
        ));
        assert!(matches!(
            bridge.request(&submit("synthetic-credential-canary")),
            Err("restricted_input")
        ));
        assert!(bridge.request(&submit("/date")).is_ok());
        assert!(matches!(bridge.request(&submit("/date")), Err("busy")));
        {
            let mut state = bridge.0.lock().unwrap();
            state.mutation = None;
            state.mutating = false;
            state.snapshot =
                Some(json!({"phase":"awaiting_confirmation","activeTurn":turn,"canCancel":true}));
            state.approval = Some(json!({"approvalId":"native-id","revision":"native-revision"}));
        }
        assert!(!bridge
            .status(None)
            .unwrap()
            .to_string()
            .contains("native-id"));
        let deny = |turn: &str| json!({"version":1,"sessionId":session,"command":"approval.deny","turnId":turn});
        assert!(matches!(bridge.request(&deny(&id())), Err("stale")));
        let mut injected = deny(&turn);
        injected["decision"] = json!("approve");
        assert!(matches!(bridge.request(&injected), Err("invalid_request")));
        assert!(bridge.request(&deny(&turn)).is_ok());
        let state = bridge.0.lock().unwrap();
        let mutation = state.mutation.as_ref().unwrap();
        assert_eq!(mutation.turn, turn);
        assert_eq!(
            mutation.payload,
            json!({"approvalId":"native-id","revision":"native-revision","decision":"deny"})
        );
    }

    #[test]
    fn restart_needs_a_native_fault_and_consumes_the_request_once() {
        let command = json!({"version":1,"command":"runtime.retry"});
        let bridge = Bridge::new(true);
        assert_eq!(bridge.restart(&command), Err("not_ready"));
        bridge.fault();
        bridge.offer_restart();
        assert_eq!(bridge.restart(&command).unwrap()["phase"], "reloading");
        assert_eq!(bridge.restart(&command), Err("not_ready"));
        assert!(bridge.take_restart());
        assert!(!bridge.take_restart());
    }
}
