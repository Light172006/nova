#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(windows)]
mod instance_windows;
#[cfg(windows)]
mod service_windows;

#[cfg(not(windows))]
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
    let service = service_windows::Service::start(
        std::env::current_dir().expect("NOVA source directory unavailable"),
        std::env::args_os().any(|arg| arg == "--owned-smoke"),
    );
    #[cfg(windows)]
    {
        let exit = builder
            .build(tauri::generate_context!())
            .expect("failed to build NOVA desktop")
            .run_return(|_, _| {});
        drop(service);
        drop(_instance);
        std::process::exit(exit);
    }

    #[cfg(not(windows))]
    builder
        .run(tauri::generate_context!())
        .expect("failed to start NOVA desktop");
}
