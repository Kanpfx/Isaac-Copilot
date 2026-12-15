use std::time::Duration;

use eventsource_stream::Eventsource;
use futures_util::{StreamExt, pin_mut};
use reqwest::Method;
use serde::Deserialize;
use serde_json::{Value, json};
use tauri::{
    AppHandle, Manager, State,
    ipc::{Channel, InvokeBody, Request},
};
use tauri_plugin_dialog::DialogExt;
use tokio::time::sleep;
use tokio_util::sync::CancellationToken;

use crate::{
    ActiveChat, Desktop,
    backend::{BackendStatus, Endpoint},
    connections::{Probe, Update},
    game_data::{self, GameMod},
    windows,
};

#[derive(Deserialize)]
#[serde(
    tag = "type",
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
pub(super) enum BackendRequest {
    Game,
    Ping,
    Knowledge,
    KnowledgeRelease,
    Threads { query: Option<String> },
    Thread { thread_id: String },
    UpdateThread { thread_id: String, update: Value },
    DeleteThread { thread_id: String },
    Settings,
    SaveSettings { settings: Value },
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct ChatRequest {
    thread_id: String,
    run_id: String,
    message: String,
    reasoning: Option<String>,
    web_search: Option<bool>,
    language: Option<String>,
}

#[tauri::command]
pub(super) fn backend_status(desktop: State<'_, Desktop>) -> BackendStatus {
    desktop.backend.status()
}

#[tauri::command]
pub(super) async fn backend_restart(
    app: AppHandle,
    desktop: State<'_, Desktop>,
) -> Result<(), String> {
    if let Ok(_guard) = desktop.operation.try_lock() {
        if matches!(desktop.backend.status(), BackendStatus::Failed { .. }) {
            desktop
                .backend
                .restart(&app, &desktop.paths, &desktop.connections)
                .await;
        }
    }
    Ok(())
}

#[tauri::command]
pub(super) async fn backend_request(
    app: AppHandle,
    desktop: State<'_, Desktop>,
    request: BackendRequest,
) -> Result<Value, String> {
    let _operation = match request {
        BackendRequest::Ping
        | BackendRequest::UpdateThread { .. }
        | BackendRequest::DeleteThread { .. } => Some(
            desktop
                .operation
                .try_lock()
                .map_err(|_| "请等当前操作结束后重试。")?,
        ),
        _ => None,
    };
    let endpoint = desktop.backend.endpoint().await?;
    let settings = matches!(
        request,
        BackendRequest::Settings | BackendRequest::SaveSettings { .. }
    );
    let seconds = if matches!(request, BackendRequest::KnowledgeRelease) {
        30
    } else {
        5
    };
    let prepared = match request {
        BackendRequest::Game => endpoint.request(Method::GET, &["api", "game-state"]),
        BackendRequest::Ping => endpoint.request(Method::POST, &["api", "game-bridge", "ping"]),
        BackendRequest::Knowledge => endpoint.request(Method::GET, &["api", "knowledge"]),
        BackendRequest::KnowledgeRelease => {
            endpoint.request(Method::GET, &["api", "knowledge", "release"])
        }
        BackendRequest::Threads { query } => {
            let request = endpoint.request(Method::GET, &["api", "threads"]);
            match query {
                Some(query) if valid_text(&query, 256) => request.query(&[("q", query)]),
                Some(_) => return Err("搜索内容无效。".into()),
                None => request,
            }
        }
        BackendRequest::Thread { thread_id } => {
            endpoint.request(Method::GET, &["api", "threads", valid_id(&thread_id)?])
        }
        BackendRequest::UpdateThread { thread_id, update } => endpoint
            .request(Method::PATCH, &["api", "threads", valid_id(&thread_id)?])
            .json(&update),
        BackendRequest::DeleteThread { thread_id } => {
            endpoint.request(Method::DELETE, &["api", "threads", valid_id(&thread_id)?])
        }
        BackendRequest::Settings => endpoint.request(Method::GET, &["api", "settings"]),
        BackendRequest::SaveSettings { settings } => endpoint
            .request(Method::PUT, &["api", "settings"])
            .json(&settings),
    };
    let result = endpoint.json(prepared, seconds).await?;
    if settings {
        let preferences = &result["preferences"];
        let key = if result["voice_available"] == true {
            preferences["voice_key"].as_str()
        } else {
            None
        };
        windows::configure_voice(key);
        if let Some(window) = app.get_webview_window("main") {
            let theme = match preferences["theme"].as_str() {
                Some("light") => Some(tauri::Theme::Light),
                Some("dark") => Some(tauri::Theme::Dark),
                _ => None,
            };
            let _ = window.set_theme(theme);
        }
    }
    Ok(result)
}

fn valid_text(value: &str, limit: usize) -> bool {
    !value.trim().is_empty() && value.encode_utf16().count() <= limit
}

fn valid_id(id: &str) -> Result<&str, String> {
    if valid_text(id, 128) && id != "." && id != ".." && !id.contains(['/', '\\']) {
        Ok(id)
    } else {
        Err("会话标识无效。".into())
    }
}

#[tauri::command]
pub(super) fn load_artwork(desktop: State<'_, Desktop>) -> Value {
    desktop.paths.artwork()
}

#[tauri::command]
pub(super) async fn select_game_directory(
    app: AppHandle,
    title: String,
) -> Result<Option<String>, String> {
    let (send, receive) = tokio::sync::oneshot::channel();
    let mut dialog = app.dialog().file().set_title(title);
    if let Some(window) = app.get_webview_window("main") {
        dialog = dialog.set_parent(&window);
    }
    dialog.pick_folder(move |result| {
        let _ = send.send(
            result
                .and_then(|path| path.into_path().ok())
                .map(|path| path.to_string_lossy().into_owned()),
        );
    });
    receive.await.map_err(|_| "无法选择游戏安装目录。".into())
}

#[tauri::command]
pub(super) fn load_connections(desktop: State<'_, Desktop>) -> Result<Value, String> {
    desktop
        .connections
        .load()
        .inspect_err(|_| log::warn!("Failed to load connections"))
}

#[tauri::command]
pub(super) fn get_game_mod(desktop: State<'_, Desktop>) -> Result<GameMod, String> {
    game_data::mod_status(
        &desktop.connections.game_directory()?,
        &desktop.paths.bridge,
    )
}

#[tauri::command]
pub(super) async fn install_game_mod(
    desktop: State<'_, Desktop>,
    directory: String,
) -> Result<GameMod, String> {
    let _guard = desktop
        .operation
        .try_lock()
        .map_err(|_| "请等当前操作结束后再安装。")?;
    let current = desktop.connections.game_directory()?;
    if current.to_string_lossy() != directory {
        return Err("游戏目录已更改，请重新确认安装位置。".into());
    }
    let source = desktop.paths.bridge.clone();
    tauri::async_runtime::spawn_blocking(move || game_data::install_mod(&current, &source))
        .await
        .map_err(|_| "Bridge 安装未完成。")?
        .inspect_err(|_| log::warn!("Bridge installation failed"))
}

#[tauri::command]
pub(super) async fn install_knowledge(
    app: AppHandle,
    desktop: State<'_, Desktop>,
    revision: String,
) -> Result<Value, String> {
    let _guard = desktop
        .operation
        .try_lock()
        .map_err(|_| "请等当前操作结束后再下载。")?;
    let endpoint = desktop.backend.endpoint().await?;
    let request = endpoint
        .request(Method::POST, &["api", "knowledge", "install"])
        .json(&json!({ "revision": revision }));
    let mut result = endpoint.json(request, 125).await?;
    if result["ok"] == true {
        let selected = desktop.paths.knowledge();
        let managed = selected == desktop.paths.managed_knowledge
            || selected.canonicalize().is_ok_and(|current| {
                desktop
                    .paths
                    .managed_knowledge
                    .canonicalize()
                    .is_ok_and(|path| current == path)
            });
        let recording = desktop.voice.lock().expect("voice job").is_some();
        let activation = if !managed {
            "override"
        } else if recording {
            "restartRequired"
        } else {
            desktop
                .backend
                .restart(&app, &desktop.paths, &desktop.connections)
                .await;
            match desktop.backend.endpoint().await {
                Ok(endpoint) => {
                    let request = endpoint.request(Method::GET, &["api", "knowledge"]);
                    match endpoint.json(request, 5).await {
                        Ok(status) if status["status"] == "ready" => "ready",
                        _ => "restartRequired",
                    }
                }
                Err(_) => "restartRequired",
            }
        };
        result["activation"] = json!(activation);
    }
    Ok(result)
}

#[tauri::command]
pub(super) async fn save_connection(
    app: AppHandle,
    desktop: State<'_, Desktop>,
    update: Update,
) -> Result<Value, String> {
    let Ok(_guard) = desktop.operation.try_lock() else {
        return Ok(failed("请等当前操作结束后再保存。"));
    };
    if matches!(desktop.backend.status(), BackendStatus::Starting) {
        return Ok(failed("请等当前操作结束后再保存。"));
    }
    let saved = match desktop.connections.save(update) {
        Ok(saved) => saved,
        Err(message) => {
            log::warn!("Failed to save connection");
            return Ok(failed(message));
        }
    };
    if saved.reload {
        desktop
            .backend
            .restart(&app, &desktop.paths, &desktop.connections)
            .await;
    }
    Ok(json!({ "ok": true, "settings": saved.settings, "modelChanged": saved.model_changed }))
}

#[tauri::command]
pub(super) async fn test_model(
    desktop: State<'_, Desktop>,
    target: Probe,
) -> Result<Value, String> {
    let Ok(_guard) = desktop.operation.try_lock() else {
        return Ok(failed("请等后端就绪且当前操作结束后再测试。"));
    };
    if !matches!(desktop.backend.status(), BackendStatus::Ready) {
        return Ok(failed("请等后端就绪且当前操作结束后再测试。"));
    }
    let endpoint = match desktop.backend.endpoint().await {
        Ok(endpoint) => endpoint,
        Err(message) => return Ok(failed(message)),
    };
    let target = match desktop.connections.resolve_probe(target) {
        Ok(target) => target,
        Err(message) => {
            log::warn!("Model probe configuration unavailable");
            return Ok(failed(message));
        }
    };
    let request = endpoint
        .request(Method::POST, &["api", "settings", "test-model"])
        .json(&target);
    Ok(endpoint
        .json(request, 12)
        .await
        .unwrap_or_else(|_| failed("无法完成连接测试，请检查后端状态。")))
}

fn failed(message: impl Into<String>) -> Value {
    json!({ "ok": false, "message": message.into() })
}

#[tauri::command]
pub(super) async fn chat_run(
    desktop: State<'_, Desktop>,
    request: ChatRequest,
    events: Channel<Value>,
) -> Result<Value, String> {
    let _guard = desktop
        .operation
        .try_lock()
        .map_err(|_| "请等当前操作结束后再试。")?;
    valid_id(&request.thread_id)?;
    valid_id(&request.run_id)?;
    if !valid_text(&request.message, 4000)
        || request
            .reasoning
            .as_deref()
            .is_some_and(|mode| !matches!(mode, "fast" | "standard" | "deep"))
    {
        return Err("对话请求无效。".into());
    }
    let endpoint = desktop.backend.endpoint().await?;
    let stop = CancellationToken::new();
    let disconnect = CancellationToken::new();
    *desktop.chat.lock().expect("active chat") = Some(ActiveChat {
        id: request.run_id.clone(),
        stop: stop.clone(),
        disconnect: disconnect.clone(),
    });
    let streamed = stream_chat(&endpoint, &request, &events, &stop, &disconnect).await;
    // The result endpoint supplies the saved reply even if the event stream failed.
    let result = if disconnect.is_cancelled() {
        Err("对话窗口已关闭。".into())
    } else {
        load_run(&endpoint, &request.run_id).await
    };
    *desktop.chat.lock().expect("active chat") = None;
    match (streamed, result) {
        (_, Ok(result)) => Ok(result),
        (Err(error), Err(_)) | (Ok(()), Err(error)) => Err(error),
    }
}

#[tauri::command]
pub(super) fn chat_stop(desktop: State<'_, Desktop>, run_id: String) {
    if let Some(chat) = desktop
        .chat
        .lock()
        .expect("active chat")
        .as_ref()
        .filter(|chat| chat.id == run_id)
    {
        chat.stop.cancel();
    }
}

async fn stream_chat(
    endpoint: &Endpoint,
    chat: &ChatRequest,
    channel: &Channel<Value>,
    stop: &CancellationToken,
    disconnect: &CancellationToken,
) -> Result<(), String> {
    let payload = json!({
        "thread_id": chat.thread_id, "run_id": chat.run_id, "message": chat.message,
        "reasoning": chat.reasoning, "web_search": chat.web_search,
        "language": chat.language
    });
    let request = endpoint
        .request(Method::POST, &["api", "agent", "runs"])
        .header("Accept", "text/event-stream")
        .json(&payload)
        .timeout(Duration::from_secs(190));
    let response = tokio::select! {
        _ = endpoint.closed.cancelled() => return Err("本地后端已退出。".into()),
        _ = disconnect.cancelled() => return Err("对话窗口已关闭。".into()),
        response = request.send() => response.map_err(|_| "无法开始对话。")?,
    };
    if !response.status().is_success() {
        return Err(format!(
            "对话接口返回 HTTP {}。",
            response.status().as_u16()
        ));
    }
    let stream = response.bytes_stream().eventsource();
    pin_mut!(stream);
    let mut started = false;
    let mut cancelled = false;
    loop {
        tokio::select! {
            _ = endpoint.closed.cancelled() => return Err("本地后端已退出。".into()),
        _ = disconnect.cancelled() => return Err("对话窗口已关闭。".into()),
            // The backend registers the run before it emits the start event.
            _ = stop.cancelled(), if started && !cancelled => {
                cancelled = true;
                let request = endpoint.request(Method::POST, &["api", "agent", "runs", &chat.run_id, "cancel"]);
                endpoint.json(request, 3).await?;
            }
            next = stream.next() => {
                let Some(next) = next else { return Ok(()); };
                let next = next.map_err(|_| "对话连接已中断。")?;
                let event: Value = serde_json::from_str(&next.data).map_err(|_| "对话事件格式无效。")?;
                match event["type"].as_str() {
                    Some("start") => started = true,
                    Some("text" | "text-reset" | "reasoning" | "tool" | "tool-args") => {
                        channel.send(event).map_err(|_| "对话窗口已关闭。")?;
                    }
                    _ => {}
                }
            }
        }
    }
}

async fn load_run(endpoint: &Endpoint, id: &str) -> Result<Value, String> {
    // A disconnected stream can leave the run pending while the backend saves its result.
    for attempt in 0..5 {
        let request = endpoint.request(Method::GET, &["api", "agent", "runs", id]);
        match endpoint.json(request, 5).await {
            Err(error) if error.contains("HTTP 409") && attempt < 4 => {
                sleep(Duration::from_millis(150)).await
            }
            result => return result,
        }
    }
    unreachable!("last attempt returns the result")
}

#[tauri::command]
pub(super) async fn voice_transcribe(
    desktop: State<'_, Desktop>,
    request: Request<'_>,
) -> Result<Value, String> {
    let InvokeBody::Raw(audio) = request.body() else {
        return Ok(voice_error("当前无法转写录音。"));
    };
    if audio.len() <= 44 || audio.len() > 960_044 {
        return Ok(voice_error("当前无法转写录音。"));
    }
    let endpoint = match desktop.backend.endpoint().await {
        Ok(endpoint) => endpoint,
        Err(_) => return Ok(voice_error("当前无法转写录音。")),
    };
    let cancel = CancellationToken::new();
    {
        let mut voice = desktop.voice.lock().expect("voice job");
        if voice.is_some() {
            return Ok(voice_error("当前无法转写录音。"));
        }
        *voice = Some(cancel.clone());
    }
    let request = endpoint
        .request(Method::POST, &["api", "voice", "transcribe"])
        .header("Content-Type", "audio/wav")
        .body(audio.clone());
    let result = tokio::select! {
        _ = cancel.cancelled() => voice_error("录音已取消。"),
        response = endpoint.json(request, 20) => response.unwrap_or_else(|_| voice_error("语音转写超时或连接中断，请重试。")),
    };
    *desktop.voice.lock().expect("voice job") = None;
    Ok(result)
}

#[tauri::command]
pub(super) fn voice_cancel(desktop: State<'_, Desktop>) {
    if let Some(voice) = desktop.voice.lock().expect("voice job").as_ref() {
        voice.cancel();
    }
}

fn voice_error(error: &str) -> Value {
    json!({ "error": error })
}

#[cfg(test)]
mod tests {
    use super::valid_id;

    #[test]
    fn rejects_path_traversal_in_local_request_ids() {
        assert!(valid_id("../settings").is_err());
    }
}
