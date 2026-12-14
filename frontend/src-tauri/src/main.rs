#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;
mod commands;
mod connections;
mod game_data;
mod paths;
mod windows;

use std::sync::{
    Mutex as SyncMutex,
    atomic::{AtomicBool, Ordering::SeqCst},
};

use backend::Backend;
use connections::Connections;
use paths::Paths;
use reqwest::Url;
use tauri::{
    AppHandle, Manager, RunEvent, WebviewWindowBuilder,
    webview::{NewWindowResponse, PageLoadEvent},
};
use tauri_plugin_log::{RotationStrategy, Target, TargetKind, TimezoneStrategy};
use tauri_plugin_opener::OpenerExt;
use tokio::sync::Mutex;
use tokio_util::sync::CancellationToken;

#[tauri::command]
fn open_logs(app: AppHandle, desktop: tauri::State<'_, Desktop>) -> Result<(), ()> {
    let path = desktop.paths.data.join("logs");
    app.opener()
        .open_path(path.to_string_lossy(), None::<&str>)
        .map_err(|_| ())
}

#[derive(serde::Deserialize, Debug)]
enum RendererIssue {
    Error,
    UnhandledRejection,
    Subscription,
    BackendRestart,
    ModelProbe,
    KnowledgeRelease,
    KnowledgeInstall,
}

#[tauri::command]
fn renderer_issue(issue: RendererIssue, line: Option<u32>, column: Option<u32>) {
    log::warn!(
        "Renderer issue={issue:?} line={} column={}",
        line.unwrap_or_default(),
        column.unwrap_or_default()
    );
}

struct ActiveChat {
    id: String,
    stop: CancellationToken,
    disconnect: CancellationToken,
}

struct Desktop {
    paths: Paths,
    backend: Backend,
    connections: Connections,
    operation: Mutex<()>,
    chat: SyncMutex<Option<ActiveChat>>,
    voice: SyncMutex<Option<CancellationToken>>,
    closing: AtomicBool,
    closed: AtomicBool,
}

fn frontend_navigation(url: &Url) -> bool {
    let local_app = url.scheme() == "https" && url.host_str() == Some("tauri.localhost");
    let vite = tauri::is_dev()
        && url.scheme() == "http"
        && url.host_str() == Some("127.0.0.1")
        && url.port() == Some(5173);
    local_app || vite
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            open_logs,
            renderer_issue,
            commands::backend_status,
            commands::backend_restart,
            commands::backend_request,
            commands::load_artwork,
            commands::select_game_directory,
            commands::get_game_mod,
            commands::install_game_mod,
            commands::install_knowledge,
            commands::load_connections,
            commands::save_connection,
            commands::test_model,
            commands::chat_run,
            commands::chat_stop,
            commands::voice_transcribe,
            commands::voice_cancel
        ])
        .setup(|app| {
            let paths = Paths::resolve(app.handle())?;
            let logging = tauri_plugin_log::Builder::new()
                .targets([Target::new(TargetKind::Folder {
                    path: paths.data.join("logs"),
                    file_name: Some("desktop".into()),
                })])
                .timezone_strategy(TimezoneStrategy::UseLocal)
                .level(log::LevelFilter::Info)
                .filter(|meta| meta.target().starts_with(module_path!()))
                .max_file_size(512_000)
                .rotation_strategy(RotationStrategy::KeepSome(2))
                .build();
            if app.handle().plugin(logging).is_err() {
                eprintln!("Could not initialize desktop logging");
            }
            log::info!(
                "Desktop started version={} development={}",
                app.package_info().version,
                paths.development
            );
            let connections = Connections::new(&paths.data);
            app.manage(Desktop {
                paths,
                backend: Backend::new()?,
                connections,
                operation: Mutex::new(()),
                chat: SyncMutex::new(None),
                voice: SyncMutex::new(None),
                closing: AtomicBool::new(false),
                closed: AtomicBool::new(false),
            });
            let handle = app.handle().clone();
            WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?
                .on_navigation(frontend_navigation)
                .on_page_load(|window, page| {
                    // A reload invalidates the current page's chat and voice channels.
                    if page.event() == PageLoadEvent::Started {
                        let desktop = window.state::<Desktop>();
                        if let Some(chat) = desktop.chat.lock().expect("active chat").as_ref() {
                            chat.disconnect.cancel();
                        }
                        if let Some(voice) = desktop.voice.lock().expect("voice job").as_ref() {
                            voice.cancel();
                        }
                        windows::configure_voice(None);
                    }
                })
                .on_new_window(move |url, _| {
                    if matches!(url.scheme(), "https" | "http") {
                        let _ = handle.opener().open_url(url.as_str(), None::<&str>);
                    }
                    NewWindowResponse::Deny
                })
                .build()?;
            windows::start_voice(app.handle().clone());
            let handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                let desktop = handle.state::<Desktop>();
                let _guard = desktop.operation.lock().await;
                desktop
                    .backend
                    .restart(&handle, &desktop.paths, &desktop.connections)
                    .await;
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("could not start Issac Agent");
    app.run(|app, event| {
        if let RunEvent::ExitRequested { api, code, .. } = event {
            let desktop = app.state::<Desktop>();
            if !desktop.closed.load(SeqCst) {
                api.prevent_exit();
                if !desktop.closing.swap(true, SeqCst) {
                    windows::stop_voice();
                    let handle = app.clone();
                    tauri::async_runtime::spawn(async move {
                        let desktop = handle.state::<Desktop>();
                        desktop.backend.stop().await;
                        desktop.closed.store(true, SeqCst);
                        handle.exit(code.unwrap_or(0));
                    });
                }
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn limits_frontend_navigation() {
        assert!(frontend_navigation(
            &Url::parse("https://tauri.localhost/index.html").unwrap()
        ));
        assert!(!frontend_navigation(
            &Url::parse("https://tauri.localhost.example/").unwrap()
        ));
    }
}
