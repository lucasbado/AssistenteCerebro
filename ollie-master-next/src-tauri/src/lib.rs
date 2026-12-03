use tauri::{AppHandle, Emitter, Manager};
use sysinfo::System;
use active_win_pos_rs::get_active_window;
use std::time::Duration;
use tokio::time::sleep;
use std::sync::atomic::{AtomicBool, Ordering};
mod desktop_voice;
mod desktop_listening;
mod local_ai;
mod watch_pairing;

static MONITORING_STARTED: AtomicBool = AtomicBool::new(false);

#[derive(serde::Serialize, Clone)]
struct HardwareStats {
    cpu: u32,
    ram: u32,
    processes: Vec<serde_json::Value>,
    audio_state: serde_json::Value,
    mic_mute: Option<i64>,
}

#[derive(serde::Serialize, Clone)]
struct WindowInfo {
    title: String,
    process: String,
}

fn backend_dir() -> std::path::PathBuf {
    std::env::var_os("OLLIE_BACKEND_DIR").map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap().to_path_buf())
}

fn load_config() {
    dotenvy::from_path(backend_dir().join(".env")).ok();
}

fn get_python_path() -> String {
    if let Ok(path) = std::env::var("OLLIE_PYTHON") { return path; }
    for name in [".venvs", ".venv", "venv"] {
        let path = backend_dir().join(name).join(if cfg!(windows) { "Scripts/python.exe" } else { "bin/python" });
        if path.exists() { return path.to_string_lossy().into_owned(); }
    }
    "python".to_string()
}

fn run_python(comando: &str, parametro: &str) -> Result<String, String> {
    use std::process::{Command, Stdio};
    let mut command = Command::new(get_python_path());
    command.arg(backend_dir().join("scripts/pc_command.py"))
        .args([comando, parametro])
        .current_dir(backend_dir())
        .stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    let child = command.spawn().map_err(|e| e.to_string())?;
    #[cfg(windows)] {
        // Delegate only to our helper, while the desktop owns foreground rights.
        #[link(name = "user32")]
        extern "system" { fn AllowSetForegroundWindow(process_id: u32) -> i32; }
        if !matches!(comando, "snapshot" | "snapshot_mixer") { unsafe { AllowSetForegroundWindow(child.id()); } }
    }
    let output = child.wait_with_output().map_err(|e| e.to_string())?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).to_string());
    }
    Ok(String::from_utf8_lossy(&output.stdout).lines().last().unwrap_or("").to_string())
}

#[tauri::command]
async fn start_monitoring(app_handle: AppHandle) {
    if MONITORING_STARTED.swap(true, Ordering::SeqCst) {
        return;
    }

    // Hardware & Voicemeeter Monitoring Loop (syncs real PC audio state with cloud/mobile)
    let app_cpu = app_handle.clone();
    tauri::async_runtime::spawn(async move {
        let mut sys = System::new_all();
        loop {
            sys.refresh_all();

            let cpu = sys.global_cpu_info().cpu_usage() as u32;
            let ram = (sys.used_memory() as f64 / sys.total_memory() as f64 * 100.0) as u32;

            let mixer_running = sys.processes().values().any(|p|
                matches!(p.name().to_ascii_lowercase().as_str(), "voicemeeterpro.exe" | "voicemeeterpro_x64.exe"));
            let audio_data: serde_json::Value = if mixer_running {
                tauri::async_runtime::spawn_blocking(|| run_python("snapshot_mixer", ""))
                    .await.ok().and_then(Result::ok).and_then(|s| serde_json::from_str(&s).ok())
                    .unwrap_or_default()
            } else { serde_json::Value::Null };

            let mut processes = sys
                .processes()
                .values()
                .filter(|p| p.cpu_usage() > 0.1)
                .collect::<Vec<_>>();

            processes.sort_by(|a, b| b.cpu_usage().partial_cmp(&a.cpu_usage()).unwrap());

            let top_procs = processes
                .iter()
                .take(5)
                .map(|p| serde_json::json!({ "n": p.name(), "c": format!("{:.1}", p.cpu_usage()) }))
                .collect::<Vec<_>>();

            let _ = app_cpu.emit("hardware-update", HardwareStats {
                cpu,
                ram,
                processes: top_procs,
                audio_state: audio_data.get("audio_state").cloned().unwrap_or(serde_json::json!({})),
                mic_mute: audio_data.get("mic_mute").and_then(|v| v.as_i64()),
            });

            sleep(Duration::from_secs(3)).await;
        }
    });

    // Active Window Monitoring Loop
    let app_win = app_handle.clone();
    tauri::async_runtime::spawn(async move {
        let mut last_title = String::new();
        loop {
            if let Ok(active_window) = get_active_window() {
                if active_window.title != last_title {
                    last_title = active_window.title.clone();
                    let _ = app_win.emit("window-update", WindowInfo {
                        title: active_window.title,
                        process: active_window.app_name,
                    });
                }
            }
            sleep(Duration::from_secs(3)).await;
        }
    });
}

#[tauri::command]
async fn close_window(app_handle: AppHandle) {
    let _ = app_handle.get_webview_window("main").unwrap().close();
}

#[tauri::command]
async fn minimize_window(app_handle: AppHandle) {
    let _ = app_handle.get_webview_window("main").unwrap().minimize();
}

#[tauri::command]
async fn maximize_window(app_handle: AppHandle) {
    if let Some(window) = app_handle.get_webview_window("main") {
        if window.is_maximized().unwrap_or(false) {
            let _ = window.unmaximize();
        } else {
            let _ = window.maximize();
        }
    }
}

#[tauri::command]
async fn activate_window(app_handle: AppHandle) -> Result<(), String> {
    let window = app_handle.get_webview_window("main").ok_or("Janela principal indisponível")?;
    window.show().map_err(|e| e.to_string())?;
    window.unminimize().map_err(|e| e.to_string())?;
    window.set_focus().map_err(|e| e.to_string())
}

#[tauri::command]
fn get_cloud_url() -> String {
    load_config();
    let env = std::env::var("ENVIRONMENT").unwrap_or_else(|_| "production".to_string());
    if env == "development" {
        std::env::var("OLLIE_LOCAL_URL").unwrap_or_else(|_| "ws://localhost:8000/api/v1/ws/alertas".to_string())
    } else {
        std::env::var("OLLIE_CLOUD_URL").unwrap_or_else(|_| "wss://assistentecellfront.onrender.com/api/v1/ws/alertas".to_string())
    }
}

#[tauri::command]
fn get_api_url() -> String {
    load_config();
    let env = std::env::var("ENVIRONMENT").unwrap_or_else(|_| "production".to_string());
    if env == "development" {
        "http://127.0.0.1:8000".to_string()
    } else {
        "https://assistentecellfront.onrender.com".to_string()
    }
}

#[tauri::command]
fn get_auth_token() -> Result<String, String> {
    load_config();
    std::env::var("OLLIE_API_TOKEN").ok().filter(|v| !v.is_empty())
        .ok_or_else(|| "Configure OLLIE_API_TOKEN no servidor e neste desktop".to_string())
}

fn desktop_request_only(command: &str) -> bool {
    matches!(command, "consulta_desktop" | "ordem_desktop" | "painel_windows" | "navegador_atalho" | "utilitario_windows"
        | "imagem_png" | "extrair_audio" | "quadro_video" | "ler_imagem" | "texto_tela" | "preencher_campo" | "abrir_conta_whatsapp" | "secretaria_chamada" | "marcar_texto_tela" | "desenho_imagem" | "papel_parede" | "tarefa_visual" | "visao_janela" | "visao_imagem" | "resumir_youtube" | "verificar_ollie")
}

#[tauri::command]
async fn execute_desktop_request(comando: String, parametro: String) -> Result<String, String> {
    if !desktop_request_only(&comando) &&
        !matches!(comando.as_str(), "abrir_url" | "media_next" | "media_prev" | "media_play_pause") {
        return Err("Pedido local desconhecido".into());
    }
    tauri::async_runtime::spawn_blocking(move || run_python(&comando, &parametro))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn execute_pc_command(comando: String, parametro: Option<String>) -> Result<String, String> {
    if desktop_request_only(&comando) { return Err("Peça esta ação no desktop".into()); }
    let parametro = parametro.unwrap_or_default();
    #[cfg(windows)]
    if comando == "mouse_move" {
        return move_cursor(&parametro);
    }
    tauri::async_runtime::spawn_blocking(move || run_python(&comando, &parametro))
        .await.map_err(|e| e.to_string())?
}

#[cfg(windows)]
fn move_cursor(parametro: &str) -> Result<String, String> {
    use std::sync::Mutex;

    #[repr(C)]
    struct Point { x: i32, y: i32 }
    #[link(name = "user32")]
    extern "system" {
        fn GetCursorPos(point: *mut Point) -> i32;
        fn SetCursorPos(x: i32, y: i32) -> i32;
    }

    fn delta(value: &str) -> Result<i32, String> {
        value.trim().parse::<i32>().ok().filter(|n| (-3000..=3000).contains(n))
            .ok_or_else(|| "Movimento do mouse inválido".to_string())
    }

    // The watch can send several deltas per second. Handle them without spawning a helper per frame.
    static CURSOR: Mutex<()> = Mutex::new(());
    let (dx, dy) = parametro.split_once(',').ok_or("Movimento do mouse inválido")?;
    let (dx, dy) = (delta(dx)?, delta(dy)?);
    let _guard = CURSOR.lock().map_err(|_| "Controle do cursor indisponível")?;
    let mut point = Point { x: 0, y: 0 };
    if unsafe { GetCursorPos(&mut point) } == 0 ||
        unsafe { SetCursorPos(point.x.saturating_add(dx), point.y.saturating_add(dy)) } == 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    Ok(r#"{"status":"ok"}"#.into())
}

#[tauri::command]
fn hide_desktop_island(app: AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
    }
}

#[tauri::command]
fn desktop_island(app: AppHandle, compact: bool) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("Janela indisponível")?;
    let result = (|| -> tauri::Result<()> {
        window.unmaximize()?;
        window.set_decorations(!compact)?;
        #[cfg(windows)]
        window.set_shadow(!compact)?;
        window.set_always_on_top(compact)?;
        window.set_skip_taskbar(compact)?;
        if compact {
            window.set_min_size(None::<tauri::Size>)?;
            let monitor = window.current_monitor()?.or(window.primary_monitor()?).ok_or(tauri::Error::WindowNotFound)?;
            let scale = monitor.scale_factor();
            let width = 560.0_f64.min(monitor.size().width as f64 / scale);
            window.set_size(tauri::LogicalSize::new(width, 200.0))?;
            window.set_position(tauri::PhysicalPosition::new(
                monitor.position().x + ((monitor.size().width as f64 - width * scale) / 2.0) as i32,
                monitor.position().y + (44.0 * scale) as i32))?;
        } else {
            window.set_min_size(Some(tauri::LogicalSize::new(640, 560)))?;
            window.set_size(tauri::LogicalSize::new(1050, 750))?;
            window.center()?;
        }
        window.emit("desktop-island", compact)?;
        window.show()?;
        window.unminimize()?;
        window.set_focus()
    })();
    result.map_err(|error| error.to_string())
}

#[tauri::command]
fn reveal_voice_surface(app: AppHandle) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("Janela indisponível")?;
    let visible = window.is_visible().map_err(|error| error.to_string())?;
    let minimized = window.is_minimized().map_err(|error| error.to_string())?;
    if visible && !minimized {
        return Ok(());
    }
    desktop_island(app, true)
}

fn reveal_desktop(app: &AppHandle) {
    let _ = desktop_island(app.clone(), false);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| reveal_desktop(app)))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .setup(|app| {
            use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
            if let Err(error) = app.global_shortcut().on_shortcut("Alt+Shift+O", |app, _, event| {
                if event.state == ShortcutState::Pressed {
                    let _ = desktop_island(app.clone(), true);
                }
            }) {
                eprintln!("Atalho da Ollie indisponível: {error}");
            }
            use tauri::menu::{Menu, MenuItem};
            use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
            let show = MenuItem::with_id(app, "show", "Abrir Ollie", true, None::<&str>)?;
            let hide = MenuItem::with_id(app, "hide", "Manter em segundo plano", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Sair da Ollie", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &hide, &quit])?;
            let mut tray = TrayIconBuilder::new().tooltip("Ollie").menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => reveal_desktop(app),
                    "hide" => { if let Some(window) = app.get_webview_window("main") { let _ = window.hide(); } }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if matches!(event, TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. }) {
                        let _ = desktop_island(tray.app_handle().clone(), true);
                    }
                });
            if let Some(icon) = app.default_window_icon() { tray = tray.icon(icon.clone()); }
            tray.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main" {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            desktop_island,
            hide_desktop_island,
            reveal_voice_surface,
            start_monitoring,
            close_window,
            minimize_window,
            maximize_window,
            activate_window,
            get_cloud_url,
            get_api_url,
            get_auth_token,
            local_ai::probe_local_ai,
            local_ai::generate_local_ai,
            desktop_voice::speak_response,
            desktop_voice::stop_speech,
            desktop_listening::desktop_listening_preferences,
            desktop_listening::save_desktop_listening_preferences,
            desktop_listening::desktop_input_devices,
            desktop_listening::start_desktop_listening,
            desktop_listening::stop_desktop_listening,
            desktop_listening::control_desktop_listening,
            execute_pc_command,
            execute_desktop_request,
            watch_pairing::watch_pairing
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|_, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                desktop_listening::shutdown();
                desktop_voice::shutdown();
            }
        });
}
