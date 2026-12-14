use std::{
    process::Stdio,
    sync::{Arc, Mutex as SyncMutex},
    time::Duration,
};

use reqwest::{Client, Method, RequestBuilder, StatusCode, Url, redirect};
use serde::Serialize;
use serde_json::Value;
use tauri::{AppHandle, Emitter};
use tokio::{
    io::{AsyncBufReadExt, BufReader},
    process::{Child, Command},
    sync::{Mutex, oneshot},
    time::{sleep, timeout},
};
use tokio_util::sync::CancellationToken;
use uuid::Uuid;

use crate::{
    connections::{Connections, Launch},
    paths::Paths,
    windows::{CREATE_NO_WINDOW, configure_voice},
};

#[derive(Clone, Serialize)]
#[serde(tag = "state", rename_all = "lowercase")]
pub enum BackendStatus {
    Starting,
    Ready,
    Failed { message: String },
}

#[derive(Clone)]
pub struct Endpoint {
    http: Client,
    origin: Url,
    token: String,
    pub closed: CancellationToken,
}

impl Endpoint {
    pub fn request(&self, method: Method, segments: &[&str]) -> RequestBuilder {
        let mut url = self.origin.clone();
        url.path_segments_mut()
            .expect("HTTP URL")
            .pop_if_empty()
            .extend(segments);
        self.http.request(method, url).bearer_auth(&self.token)
    }

    pub async fn json(&self, request: RequestBuilder, seconds: u64) -> Result<Value, String> {
        tokio::select! {
            _ = self.closed.cancelled() => Err("本地后端已退出。".into()),
            result = request_json(request, seconds) => result,
        }
    }
}

async fn request_json(request: RequestBuilder, seconds: u64) -> Result<Value, String> {
    let response = request
        .timeout(Duration::from_secs(seconds))
        .send()
        .await
        .map_err(|error| {
            log::warn!(
                "Backend request failed timeout={} connect={}",
                error.is_timeout(),
                error.is_connect()
            );
            "无法连接本地后端。"
        })?;
    if !response.status().is_success() {
        log::warn!(
            "Backend request failed http_status={}",
            response.status().as_u16()
        );
        return Err(format!(
            "本地接口返回 HTTP {}。",
            response.status().as_u16()
        ));
    }
    if response.status() == StatusCode::NO_CONTENT {
        return Ok(Value::Null);
    }
    response.json().await.map_err(|_| {
        log::warn!("Invalid backend JSON response");
        "本地后端响应无效。".into()
    })
}

struct Running {
    endpoint: Endpoint,
    stop: oneshot::Sender<()>,
    finished: oneshot::Receiver<()>,
}

impl Running {
    async fn stop(self) {
        let _ = self.stop.send(());
        let _ = self.finished.await;
    }
}

pub struct Backend {
    http: Client,
    process: Mutex<Option<Running>>,
    status: Arc<SyncMutex<BackendStatus>>,
}

impl Backend {
    pub fn new() -> reqwest::Result<Self> {
        Ok(Self {
            http: Client::builder()
                .redirect(redirect::Policy::none())
                .no_proxy()
                .connect_timeout(Duration::from_secs(2))
                .build()?,
            process: Mutex::new(None),
            status: Arc::new(SyncMutex::new(BackendStatus::Starting)),
        })
    }

    pub fn status(&self) -> BackendStatus {
        self.status.lock().expect("backend status").clone()
    }

    pub async fn endpoint(&self) -> Result<Endpoint, String> {
        self.process
            .lock()
            .await
            .as_ref()
            .filter(|running| !running.endpoint.closed.is_cancelled())
            .map(|running| running.endpoint.clone())
            .ok_or_else(|| "本地后端尚未就绪。".into())
    }

    pub async fn restart(&self, app: &AppHandle, paths: &Paths, connections: &Connections) {
        let mut process = self.process.lock().await;
        publish(app, &self.status, BackendStatus::Starting);
        configure_voice(None);
        if let Some(previous) = process.take() {
            previous.stop().await;
        }
        let started = match connections.launch() {
            Ok(launch) => self.start(app, paths, launch).await,
            Err(message) => {
                log::error!("Backend startup failed stage=connections");
                Err(message)
            }
        };
        match started {
            Ok(running) => *process = Some(running),
            Err(message) => publish(app, &self.status, BackendStatus::Failed { message }),
        }
    }

    pub async fn stop(&self) {
        if let Some(running) = self.process.lock().await.take() {
            running.stop().await;
        }
    }

    async fn start(
        &self,
        app: &AppHandle,
        paths: &Paths,
        launch: Launch,
    ) -> Result<Running, String> {
        let token = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        let mut command = if paths.development {
            let mut command = Command::new(paths.backend.join(".venv/Scripts/python.exe"));
            command.args(["-m", "issac_backend"]);
            command
        } else {
            Command::new(paths.backend.join("issac-backend.exe"))
        };
        command
            .current_dir(&paths.backend)
            .arg("--data-dir")
            .arg(&paths.data)
            .arg("--knowledge-db")
            .arg(paths.knowledge())
            .arg("--managed-knowledge-db")
            .arg(&paths.managed_knowledge);
        if let Some(bridge) = launch.game_bridge {
            command.arg("--game-bridge").arg(bridge);
        }
        if let Some(variant) = launch.game_variant {
            command.arg("--game-variant").arg(variant);
        }
        for key in [
            "DEEPSEEK_API_KEY",
            "DEEPSEEK_BASE_URL",
            "DEEPSEEK_MODEL",
            "OPENROUTER_API_KEY",
            "OPENROUTER_BASE_URL",
            "OPENROUTER_MODEL",
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "OPENAI_MODEL",
        ] {
            command.env_remove(key);
        }
        let mut child = command
            .envs(launch.env)
            .env("ISSAC_BACKEND_TOKEN", &token)
            .env("PYTHONUTF8", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .creation_flags(CREATE_NO_WINDOW)
            .kill_on_drop(true)
            .spawn()
            .inspect_err(|error| {
                log::error!("Backend spawn failed os_error={:?}", error.raw_os_error())
            })
            .map_err(|error| format!("无法启动本地后端（{error}）。"))?;
        let stdin = child.stdin.take();
        let stdout = child.stdout.take().expect("backend stdout pipe");
        let ready = timeout(Duration::from_secs(15), self.health(stdout, token)).await;
        let endpoint = match ready {
            Ok(Ok(endpoint)) => endpoint,
            failed => {
                log::error!("Backend health check failed timeout={}", failed.is_err());
                drop(stdin);
                close_child(&mut child).await;
                return Err(match failed {
                    Ok(Err(message)) => message,
                    _ => "本地后端启动超时。".into(),
                });
            }
        };

        let (stop, stop_request) = oneshot::channel();
        let (notify, finished) = oneshot::channel();
        let app = app.clone();
        let status = self.status.clone();
        let closed = endpoint.closed.clone();
        // Publish Ready before handing the child to its exit watcher.
        log::info!("Backend ready");
        publish(&app, &status, BackendStatus::Ready);
        tauri::async_runtime::spawn(async move {
            tokio::select! {
                biased;
                _ = stop_request => {
                    closed.cancel();
                    drop(stdin);
                    close_child(&mut child).await;
                }
                result = child.wait() => {
                    log::error!("Unexpected backend exit code={:?}", result.as_ref().ok().and_then(|status| status.code()));
                    closed.cancel();
                    configure_voice(None);
                    drop(stdin);
                    let message = match result {
                        Ok(exit) => format!("本地后端已退出（{exit}）。"),
                        Err(_) => "无法查询本地后端进程。".into(),
                    };
                    publish(&app, &status, BackendStatus::Failed { message });
                }
            }
            let _ = notify.send(());
        });
        Ok(Running {
            endpoint,
            stop,
            finished,
        })
    }

    async fn health(
        &self,
        stdout: tokio::process::ChildStdout,
        token: String,
    ) -> Result<Endpoint, String> {
        let mut lines = BufReader::new(stdout).lines();
        let line = lines
            .next_line()
            .await
            .map_err(|_| "无法读取后端启动信息。")?
            .ok_or("后端进程在启动阶段退出，请检查后台日志。")?;
        let port = line
            .trim()
            .parse::<u16>()
            .ok()
            .filter(|port| *port > 0)
            .ok_or("后端返回的端口无效。")?;
        let endpoint = Endpoint {
            http: self.http.clone(),
            origin: Url::parse(&format!("http://127.0.0.1:{port}")).expect("loopback URL"),
            token,
            closed: CancellationToken::new(),
        };
        loop {
            let request = endpoint
                .request(Method::GET, &["api", "healthz"])
                .timeout(Duration::from_secs(1));
            match request.send().await {
                Ok(response) if response.status().is_success() => {
                    let body = response
                        .json::<Value>()
                        .await
                        .map_err(|_| "后端健康检查响应无效。")?;
                    if body["status"] == "ok" {
                        return Ok(endpoint);
                    }
                    return Err("后端健康检查响应无效。".into());
                }
                Ok(response) => {
                    return Err(format!(
                        "后端健康检查返回 HTTP {}。",
                        response.status().as_u16()
                    ));
                }
                Err(error) if error.is_connect() || error.is_timeout() => {
                    sleep(Duration::from_millis(100)).await
                }
                Err(_) => return Err("无法完成后端健康检查。".into()),
            }
        }
    }
}

async fn close_child(child: &mut Child) {
    if !matches!(
        timeout(Duration::from_secs(3), child.wait()).await,
        Ok(Ok(_))
    ) {
        let _ = child.kill().await;
    }
}

fn publish(app: &AppHandle, status: &SyncMutex<BackendStatus>, next: BackendStatus) {
    *status.lock().expect("backend status") = next.clone();
    let _ = app.emit_to("main", "backend-status", next);
}
