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

#[derive(Default)]
struct CoreState {
    info: Mutex<Option<CoreInfo>>,
    /// An update was installed and the app should restart the next time the HUD is hidden.
    pending_restart: Mutex<bool>,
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

#[tauri::command]
fn quit_app(app: AppHandle) {
    app.exit(0);
}

struct TrayArm(MenuItem<tauri::Wry>);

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

/// Runs the bundled `jarvis-core` sidecar (release builds).
#[cfg(not(debug_assertions))]
fn run_core_once(app: &AppHandle) -> std::io::Result<()> {
    use tauri_plugin_shell::process::CommandEvent;
    use tauri_plugin_shell::ShellExt;
    let cmd = app
        .shell()
        .sidecar("jarvis-core")
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::NotFound, e.to_string()))?;
    let (mut rx, _child) = cmd
        .spawn()
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::Other, e.to_string()))?;
    let mut buf = String::new();
    tauri::async_runtime::block_on(async {
        while let Some(ev) = rx.recv().await {
            match ev {
                CommandEvent::Stdout(bytes) => {
                    buf.push_str(&String::from_utf8_lossy(&bytes));
                    while let Some(pos) = buf.find('\n') {
                        let line: String = buf.drain(..=pos).collect();
                        if let Some(info) = parse_ready(&line) {
                            publish_core(app, info);
                        }
                    }
                }
                CommandEvent::Terminated(_) | CommandEvent::Error(_) => break,
                _ => {}
            }
        }
    });
    Ok(())
}

/// Restart the sidecar with backoff if it dies; the frontend reconnects on `core-ready`.
fn supervise_core(app: AppHandle) {
    std::thread::spawn(move || {
        let mut fails: u32 = 0;
        loop {
            let started = std::time::Instant::now();
            let _ = run_core_once(&app);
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
            quit_app
        ])
        .on_window_event(|window, event| {
            // Closing never quits: it hides to tray.
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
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
                                let _ = app.emit("hotkey", "disarm");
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
                        let _ = app.emit("tray", "toggle-arm");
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
