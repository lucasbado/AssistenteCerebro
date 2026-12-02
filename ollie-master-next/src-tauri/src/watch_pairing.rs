use std::process::{Command, Stdio};

#[tauri::command]
pub async fn watch_pairing(action: String) -> Result<serde_json::Value, String> {
    if !["start", "status", "cancel"].contains(&action.as_str()) {
        return Err("Ação de pareamento inválida".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let directory = std::env::var_os("OLLIE_WATCH_BRIDGE_DIR").map(std::path::PathBuf::from)
            .unwrap_or_else(|| super::backend_dir().parent().unwrap().join("Projetos/ComRelog/pc"));
        let mut command = Command::new(super::get_python_path());
        command.arg(directory.join("pairing_cli.py")).arg(action)
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
        #[cfg(windows)] {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        let output = command.output().map_err(|_| "Não consegui abrir a ponte do relógio")?;
        let value: serde_json::Value = serde_json::from_slice(&output.stdout)
            .map_err(|_| "A ponte do relógio não respondeu")?;
        if let Some(error) = value.get("error").and_then(|v| v.as_str()) { return Err(error.to_string()); }
        Ok(value)
    }).await.map_err(|e| e.to_string())?
}
