#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(windows)]
mod instance_windows;
#[cfg(windows)]
mod service_windows;

use tauri::Manager;

fn main() {
    #[cfg(windows)]
    let _instance = match instance_windows::acquire() {
        Ok(instance_windows::Outcome::Primary(guard)) => guard,
        Ok(instance_windows::Outcome::Activated) => return,
        Err(message) => {
            use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};
            let message: Vec<u16> = message.encode_utf16().chain(Some(0)).collect();
            let title: Vec<u16> = "NOVA".encode_utf16().chain(Some(0)).collect();
            unsafe {
                MessageBoxW(
                    std::ptr::null_mut(),
                    message.as_ptr(),
                    title.as_ptr(),
                    MB_OK | MB_ICONERROR,
                );
            }
            std::process::exit(1);
        }
    };

    let builder = tauri::Builder::default();
    #[cfg(not(windows))]
    let builder = builder.plugin(tauri_plugin_single_instance::init(|app, _, _| {
        if let Some(window) = app.get_webview_window("main") {
            let _ = window.unminimize();
            let _ = window.show();
            let _ = window.set_focus();
        }
    }));
    #[cfg(windows)]
    {
        let service = service_windows::Lifecycle::default();
        let setup = service.clone();
        let on_exit = service.clone();
        let exit = builder
            .setup(move |app| {
                let window = app
                    .get_webview_window("main")
                    .ok_or("NOVA window is missing")?;
                setup.attach(window.hwnd()?.0)?;
                setup.start(
                    std::env::current_dir()?,
                    std::env::args_os().any(|arg| arg == "--owned-smoke"),
                );
                Ok(())
            })
            .build(tauri::generate_context!())
            .expect("failed to build NOVA desktop")
            .run_return(move |_, event| {
                if matches!(event, tauri::RunEvent::Exit) {
                    on_exit.stop();
                }
            });
        service.stop();
        drop(_instance);
        std::process::exit(exit);
    }

    #[cfg(not(windows))]
    builder
        .run(tauri::generate_context!())
        .expect("failed to start NOVA desktop");
}
