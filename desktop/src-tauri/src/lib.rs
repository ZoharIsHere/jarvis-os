//! JARVIS-OS HUD shell.
//! Responsibilities: launch + supervise the `jarvis-core` sidecar, tray, hotkeys,
//! single instance, autostart, updater. All UI lives in the web frontend.

use std::io::{BufRead, BufReader};
use std::sync::Mutex;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, WebviewWindow};

#[derive(Clone, Serialize, Deserialize, Debug)]
pub struct CoreInfo {
    pub port: u16,
    pub token: String,
}

struct CoreState {
    info: Mutex<Option<CoreInfo>>,
    /// An update was installed and the app should restart the next time the HUD is hidden.
    pending_restart: Mutex<bool>,
    /// Last armed state the core confirmed (true until a disarm succeeds).
    armed: std::sync::atomic::AtomicBool,
}

impl Default for CoreState {
    fn default() -> Self {
        CoreState {
            info: Mutex::new(None),
            pending_restart: Mutex::new(false),
            armed: std::sync::atomic::AtomicBool::new(true),
        }
    }
}

// ---------------------------------------------------------------- window helpers

fn main_window(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

fn show_hud(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
        let _ = app.emit("hud-visibility", true);
    }
}

fn hide_hud(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.hide();
        let _ = app.emit("hud-visibility", false);
    }
    // Idle moment: apply a downloaded update now.
    let st = app.state::<CoreState>();
    let pending = *st.pending_restart.lock().unwrap();
    if pending {
        app.restart();
    }
}

fn toggle_hud(app: &AppHandle) {
    let visible = main_window(app).map(|w| w.is_visible().unwrap_or(false)).unwrap_or(false);
    if visible {
        hide_hud(app);
    } else {
        show_hud(app);
    }
}

// ---------------------------------------------------------------- commands

#[tauri::command]
fn get_core_info(state: tauri::State<'_, CoreState>) -> Option<CoreInfo> {
    state.info.lock().unwrap().clone()
}

#[tauri::command]
fn hud_visible(app: AppHandle) -> bool {
    main_window(&app).map(|w| w.is_visible().unwrap_or(false)).unwrap_or(false)
}

#[tauri::command]
fn show_window(app: AppHandle) {
    show_hud(&app);
}

#[tauri::command]
fn hide_window(app: AppHandle) {
    hide_hud(&app);
}

#[tauri::command]
fn set_always_on_top(app: AppHandle, on: bool) {
    if let Some(w) = main_window(&app) {
        let _ = w.set_always_on_top(on);
    }
}

#[tauri::command]
fn set_armed_label(app: AppHandle, armed: bool) {
    // keep tray text in sync (frontend is the source of truth for armed state)
    if let Some(item) = app.try_state::<TrayArm>() {
        let _ = item.0.set_text(if armed { "Disarm" } else { "Arm" });
    }
}

/// Kill switch / arm, performed by the shell itself over authenticated loopback HTTP so it never depends on
/// the HUD websocket (or the webview) being alive. Emits `kill-switch` {ok, armed, error?} for the HUD toast.
fn set_armed_http(app: &AppHandle, armed: bool) {
    use std::sync::atomic::Ordering;
    let app = app.clone();
    std::thread::spawn(move || {
        let info = app.state::<CoreState>().info.lock().unwrap().clone();
        let body = serde_json::json!({ "armed": armed }).to_string();
        let mut last = String::from("core is not running");
        let mut ok = false;
        if let Some(info) = info {
            for _ in 0..2 {
                match post_to_core_timeout(&info, "/settings", &body, Duration::from_secs(4)) {
                    Ok(true) => {
                        ok = true;
                        break;
                    }
                    Ok(false) => last = "core rejected the request".into(),
                    Err(e) => last = e,
                }
            }
        }
        if ok {
            app.state::<CoreState>().armed.store(armed, Ordering::SeqCst);
            if let Some(item) = app.try_state::<TrayArm>() {
                let _ = item.0.set_text(if armed { "Disarm" } else { "Arm" });
            }
        }
        let _ = app.emit(
            "kill-switch",
            serde_json::json!({ "ok": ok, "armed": armed, "error": if ok { serde_json::Value::Null } else { last.into() } }),
        );
    });
}

#[tauri::command]
fn set_armed(app: AppHandle, armed: bool) {
    set_armed_http(&app, armed);
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    app.exit(0);
}

struct TrayArm(MenuItem<tauri::Wry>);

// ---------------------------------------------------------------- SSO sign-in window

/// Connector id -> (host whose session cookie we harvest, cookie-name prefix, landing path prefixes
/// that prove the sign-in finished). Only listed connectors can open an SSO window.
/// Fixed browser identity for sign-in windows; core uses the identical string (connectors/_util.py
/// BROWSER_USER_AGENT) so firewalled portals see the same client before and after the hand-over.
const SSO_USER_AGENT: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0";

fn sso_target(connector_id: &str) -> Option<(&'static str, &'static str, &'static [&'static str])> {
    match connector_id {
        "lemida" => Some(("lemida.biu.ac.il", "MoodleSession", &["/my/", "/course/"])),
        // ID number + SMS sign-in; empty prefix = hand over every cookie of the pinned host.
        "inbar" => Some(("inbar.biu.ac.il", "", &["/live/main.aspx"])),
        _ => None,
    }
}

/// Minimal loopback HTTP/1.1 POST to the core (no extra dependency). The cookie never reaches the HUD JS.
/// Like `post_to_core` but also returns the core's error text (for showing *why* a sign-in failed).
fn post_to_core_detail(info: &CoreInfo, path: &str, body: &str) -> (bool, String) {
    match post_to_core_raw(info, path, body, Duration::from_secs(30)) {
        Ok(resp) => {
            let ok = resp.starts_with("HTTP/1.1 200") || resp.starts_with("HTTP/1.0 200");
            let json = resp.split("\r\n\r\n").nth(1).unwrap_or("");
            let err = serde_json::from_str::<serde_json::Value>(json.trim())
                .ok()
                .and_then(|v| v.get("error").or_else(|| v.get("detail")).and_then(|e| e.as_str()).map(String::from))
                .unwrap_or_default();
            (ok, err)
        }
        Err(e) => (false, format!("could not reach the JARVIS core: {e}")),
    }
}

fn post_to_core_timeout(info: &CoreInfo, path: &str, body: &str, timeout: Duration) -> Result<bool, String> {
    let resp = post_to_core_raw(info, path, body, timeout)?;
    Ok(resp.starts_with("HTTP/1.1 200") || resp.starts_with("HTTP/1.0 200"))
}

fn post_to_core_raw(info: &CoreInfo, path: &str, body: &str, timeout: Duration) -> Result<String, String> {
    use std::io::{Read, Write};
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], info.port));
    let mut s = std::net::TcpStream::connect_timeout(&addr, timeout).map_err(|e| e.to_string())?;
    s.set_read_timeout(Some(timeout)).ok();
    s.set_write_timeout(Some(timeout)).ok();
    let req = format!(
        "POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nX-Jarvis-Token: {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        info.port, info.token, body.len()
    );
    s.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
    let mut resp = String::new();
    s.read_to_string(&mut resp).map_err(|e| e.to_string())?;
    Ok(resp)
}

/// Opens a dedicated webview on `url` (https, and the connector's own host only). When the page reaches a
/// post-login landing path, reads the host's cookies through the native cookie API (HttpOnly included),
/// keeps only `MoodleSession*`, posts them to the core and closes the window. Nothing is logged or emitted.
#[tauri::command]
async fn open_sso_window(app: AppHandle, url: String, connector_id: String) -> Result<(), String> {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::Arc;
    use tauri::webview::PageLoadEvent;
    use tauri::{WebviewUrl, WebviewWindowBuilder};

    let (host, prefix, landings) = sso_target(&connector_id).ok_or("unknown connector")?;
    let start: tauri::Url = url.parse().map_err(|_| "bad url")?;
    if start.scheme() != "https" || start.host_str() != Some(host) {
        return Err("url not allowed".into());
    }
    let label = format!("sso-{connector_id}");
    if let Some(w) = app.get_webview_window(&label) {
        let _ = w.set_focus();
        return Ok(());
    }
    let busy = Arc::new(AtomicBool::new(false));
    let app2 = app.clone();
    let cid = connector_id.clone();
    WebviewWindowBuilder::new(&app, &label, WebviewUrl::External(start))
        .title(if connector_id == "inbar" { "Sign in - Inbar (ID + SMS code)" } else { "Sign in - Bar-Ilan" })
        .inner_size(520.0, 720.0)
        .user_agent(SSO_USER_AGENT)
        // https only: the IdP chain (Microsoft etc.) is not pinned, but nothing plain-text or custom-scheme.
        .on_navigation(|u| u.scheme() == "https")
        .on_page_load(move |wv, payload| {
            if !matches!(payload.event(), PageLoadEvent::Finished) {
                return;
            }
            let u = payload.url().clone();
            let path = u.path().to_ascii_lowercase();
            if u.host_str() != Some(host) || !landings.iter().any(|p| path.starts_with(p)) {
                return;
            }
            if busy.swap(true, Ordering::SeqCst) {
                return;
            }
            let (wv, app, busy, cid) = (wv.clone(), app2.clone(), busy.clone(), cid.clone());
            // cookies_for_url must not run on the event-loop thread (deadlocks on Windows).
            std::thread::spawn(move || {
                let cookie = wv.cookies_for_url(u).ok().and_then(|cs| {
                    let picked: Vec<String> = cs
                        .into_iter()
                        .filter(|c| c.name().starts_with(prefix) && !c.value().is_empty())
                        .map(|c| format!("{}={}", c.name(), c.value()))
                        .collect();
                    if picked.is_empty() {
                        None
                    } else if prefix.is_empty() {
                        Some(picked.join("; "))
                    } else {
                        picked.into_iter().next()
                    }
                });
                let info = app.state::<CoreState>().info.lock().unwrap().clone();
                let (ok, error) = match (cookie, info) {
                    (None, _) => (false, "no session cookies were found after sign-in".to_string()),
                    (_, None) => (false, "the JARVIS core is not running".to_string()),
                    (Some(cookie), Some(info)) => {
                        let body = serde_json::json!({ "mode": "cookie", "cookie": cookie }).to_string();
                        post_to_core_detail(&info, &format!("/setup/login/{cid}"), &body)
                    }
                };
                if ok {
                    if let Some(w) = app.get_webview_window(&format!("sso-{cid}")) {
                        let _ = w.close();
                    }
                }
                let _ = app.emit("sso-result", serde_json::json!({ "connector": cid, "ok": ok, "error": error }));
                busy.store(false, Ordering::SeqCst); // on failure the user can keep browsing and retry
            });
        })
        .build()
        .map_err(|e| e.to_string())?;
    Ok(())
}

// ---------------------------------------------------------------- sidecar supervision

fn parse_ready(line: &str) -> Option<CoreInfo> {
    let rest = line.trim().strip_prefix("JARVIS_READY")?.trim();
    serde_json::from_str::<CoreInfo>(rest).ok()
}

fn publish_core(app: &AppHandle, info: CoreInfo) {
    {
        let st = app.state::<CoreState>();
        *st.info.lock().unwrap() = Some(info.clone());
    }
    let _ = app.emit("core-ready", info);
}

/// Runs `python -m core` from the repo root (debug builds only).
#[cfg(debug_assertions)]
fn run_core_once(app: &AppHandle) -> std::io::Result<()> {
    use std::process::{Command, Stdio};
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let python = std::env::var("JARVIS_PYTHON").unwrap_or_else(|_| "python".into());
    let mut cmd = Command::new(python);
    cmd.args(["-m", "core"]).current_dir(root).stdout(Stdio::piped()).stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = cmd.spawn()?;
    if let Some(out) = child.stdout.take() {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            if let Some(info) = parse_ready(&line) {
                publish_core(app, info);
            }
        }
    }
    let _ = child.wait();
    Ok(())
}

/// Runs the bundled `jarvis-core` (release builds): a plain child process next to this exe.
/// (The shell plugin's sidecar API failed silently on installed builds; std::process is simpler.)
#[cfg(not(debug_assertions))]
fn run_core_once(app: &AppHandle) -> std::io::Result<()> {
    use std::process::{Command, Stdio};
    let dir = std::env::current_exe()?
        .parent()
        .map(|p| p.to_path_buf())
        .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::NotFound, "no exe dir"))?;
    let exe = dir.join(if cfg!(windows) { "jarvis-core.exe" } else { "jarvis-core" });
    if !exe.is_file() {
        return Err(std::io::Error::new(std::io::ErrorKind::NotFound, format!("missing {}", exe.display())));
    }
    let mut cmd = Command::new(&exe);
    cmd.current_dir(&dir)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = cmd.spawn()?;
    if let Some(out) = child.stdout.take() {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            if let Some(info) = parse_ready(&line) {
                publish_core(app, info);
            }
        }
    }
    let status = child.wait()?;
    Err(std::io::Error::new(std::io::ErrorKind::Other, format!("jarvis-core exited: {status}")))
}

/// Append a line to `<app log dir>/core-launch.log` so launch failures are never invisible.
fn log_launch(app: &AppHandle, msg: &str) {
    if let Ok(dir) = app.path().app_log_dir() {
        let _ = std::fs::create_dir_all(&dir);
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(dir.join("core-launch.log")) {
            use std::io::Write;
            let ts = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let _ = writeln!(f, "{ts} {msg}");
        }
    }
}

/// Restart the sidecar with backoff if it dies; the frontend reconnects on `core-ready`.
fn supervise_core(app: AppHandle) {
    std::thread::spawn(move || {
        let mut fails: u32 = 0;
        loop {
            let started = std::time::Instant::now();
            if let Err(e) = run_core_once(&app) {
                log_launch(&app, &format!("core stopped: {e}"));
            }
            let _ = app.emit("core-exit", ());
            if started.elapsed() > Duration::from_secs(60) {
                fails = 0;
            } else {
                fails += 1;
            }
            let wait = Duration::from_secs((2u64 << fails.min(5)).min(60));
            std::thread::sleep(wait);
        }
    });
}

// ---------------------------------------------------------------- updater (silent, applied on idle)

#[cfg(desktop)]
fn start_updater(app: AppHandle) {
    use tauri_plugin_updater::UpdaterExt;
    tauri::async_runtime::spawn(async move {
        tokio_sleep(Duration::from_secs(90)).await;
        loop {
            if let Ok(updater) = app.updater() {
                if let Ok(Some(update)) = updater.check().await {
                    if update.download_and_install(|_, _| {}, || {}).await.is_ok() {
                        let hidden = main_window(&app).map(|w| !w.is_visible().unwrap_or(true)).unwrap_or(true);
                        if hidden {
                            app.restart();
                        } else {
                            *app.state::<CoreState>().pending_restart.lock().unwrap() = true;
                        }
                        return;
                    }
                }
            }
            tokio_sleep(Duration::from_secs(6 * 3600)).await;
        }
    });
}

async fn tokio_sleep(d: Duration) {
    // tauri's async runtime re-exports tokio; avoid a direct dependency.
    tauri::async_runtime::spawn_blocking(move || std::thread::sleep(d)).await.ok();
}

// ---------------------------------------------------------------- run

pub fn run() {
    let hidden_start = std::env::args().any(|a| a == "--hidden");

    let mut builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_hud(app);
        }))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            Some(vec!["--hidden"]),
        ))
        .manage(CoreState::default());

    builder = builder
        .invoke_handler(tauri::generate_handler![
            get_core_info,
            hud_visible,
            show_window,
            hide_window,
            set_always_on_top,
            set_armed_label,
            set_armed,
            quit_app,
            open_sso_window
        ])
        .on_window_event(|window, event| {
            // Closing never quits: it hides to tray.
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.label() != "main" {
                    return; // e.g. the SSO sign-in window closes normally
                }
                api.prevent_close();
                hide_hud(window.app_handle());
            }
        });

    builder
        .setup(move |app| {
            let handle = app.handle().clone();

            // ---- global shortcuts
            {
                use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
                let wake = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT), Code::KeyJ);
                let kill = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT | Modifiers::SHIFT), Code::KeyJ);
                app.handle().plugin(
                    tauri_plugin_global_shortcut::Builder::new()
                        .with_handler(move |app, shortcut, event| {
                            if event.state() != ShortcutState::Pressed {
                                return;
                            }
                            if shortcut == &kill {
                                set_armed_http(app, false);
                            } else if shortcut == &wake {
                                let was_visible = main_window(app).map(|w| w.is_visible().unwrap_or(false)).unwrap_or(false);
                                toggle_hud(app);
                                if !was_visible {
                                    let _ = app.emit("hotkey", "wake");
                                }
                            }
                        })
                        .build(),
                )?;
                let gs = app.global_shortcut();
                let _ = gs.register(wake);
                let _ = gs.register(kill);
            }

            // ---- updater (only when a real pubkey has been injected by CI)
            #[cfg(desktop)]
            {
                let pubkey_ok = app
                    .config()
                    .plugins
                    .0
                    .get("updater")
                    .and_then(|v| v.get("pubkey"))
                    .and_then(|v| v.as_str())
                    .map(|k| !k.is_empty() && k != "__TAURI_PUBKEY__")
                    .unwrap_or(false);
                if pubkey_ok {
                    app.handle().plugin(tauri_plugin_updater::Builder::new().build())?;
                    start_updater(handle.clone());
                }
            }

            // ---- tray
            let open = MenuItem::with_id(app, "open", "Open", true, None::<&str>)?;
            let arm = MenuItem::with_id(app, "arm", "Disarm", true, None::<&str>)?;
            let pair = MenuItem::with_id(app, "pair", "Pair phone", true, None::<&str>)?;
            let settings = MenuItem::with_id(app, "settings", "Settings", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let sep = PredefinedMenuItem::separator(app)?;
            let sep2 = PredefinedMenuItem::separator(app)?;
            let menu = Menu::with_items(app, &[&open, &arm, &sep, &pair, &settings, &sep2, &quit])?;
            app.manage(TrayArm(arm.clone()));

            let mut tray = TrayIconBuilder::with_id("main")
                .tooltip("JARVIS")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "open" => {
                        show_hud(app);
                        let _ = app.emit("hotkey", "wake");
                    }
                    "arm" => {
                        use std::sync::atomic::Ordering;
                        let now_armed = app.state::<CoreState>().armed.load(Ordering::SeqCst);
                        set_armed_http(app, !now_armed);
                    }
                    "pair" => {
                        show_hud(app);
                        let _ = app.emit("tray", "pair");
                    }
                    "settings" => {
                        show_hud(app);
                        let _ = app.emit("tray", "settings");
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        show_hud(tray.app_handle());
                        let _ = tray.app_handle().emit("hotkey", "wake");
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;

            // ---- sidecar
            supervise_core(handle.clone());

            // Start hidden in tray unless launched manually (no --hidden flag).
            if !hidden_start {
                show_hud(&handle);
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running JARVIS HUD");
}
