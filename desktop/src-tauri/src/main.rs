#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(windows)]
mod bridge;
#[cfg(windows)]
mod instance_windows;
#[cfg(windows)]
mod protocol;
#[cfg(windows)]
mod service_windows;

#[cfg(not(windows))]
use tauri::Manager;

fn main() {
    #[cfg(windows)]
    let _instance = match instance_windows::acquire() {
        Ok(instance_windows::Outcome::Primary(guard)) => guard,
        Ok(instance_windows::Outcome::Activated | instance_windows::Outcome::Relaunched) => return,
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
        let bridge = bridge::Bridge::new(std::env::args_os().any(|arg| arg == "--synthetic-text"));
        let pages = bridge.clone();
        let exit = builder
            .manage(bridge.clone())
            .invoke_handler(tauri::generate_handler![
                bridge::runtime_snapshot,
                bridge::runtime_text
            ])
            .on_page_load(move |view, _| {
                if view.label() == "main" {
                    pages.refresh()
                }
            })
            .setup(move |app| {
                let window =
                    tauri::WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?
                        .on_navigation(|url| {
                            bridge::trusted("main", url)
                                || (cfg!(debug_assertions)
                                    && url.as_str() == "http://127.0.0.1:1420/")
                        })
                        .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
                        .build()?;
                setup.attach(window.hwnd()?.0)?;
                setup.start(
                    std::env::current_dir()?,
                    std::env::args_os().any(|arg| arg == "--owned-smoke"),
                    bridge,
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
        .setup(|app| {
            tauri::WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?.build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("failed to start NOVA desktop");
}
