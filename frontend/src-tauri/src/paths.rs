use std::{
    env, fs,
    io::Cursor,
    path::{Path, PathBuf},
};

use base64::{Engine, engine::general_purpose::STANDARD};
use image::{ImageFormat, load_from_memory_with_format};
use serde_json::{Value, json};
use tauri::{AppHandle, Manager};

const ICON: &[u8] = include_bytes!("../../../assets/desktop/icon.png");
const DEFAULT_PLAYER_AVATAR: &[u8] = include_bytes!("../../../assets/desktop/player-avatar.png");
const AGENT_AVATAR: &[u8] = include_bytes!("../../../assets/desktop/agent-avatar.png");

pub struct Paths {
    pub data: PathBuf,
    pub managed_knowledge: PathBuf,
    knowledge_override: Option<PathBuf>,
    development_knowledge: PathBuf,
    pub bridge: PathBuf,
    pub backend: PathBuf,
    pub development: bool,
}

impl Paths {
    pub fn resolve(app: &AppHandle) -> tauri::Result<Self> {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let development = tauri::is_dev();
        let data = match env::var_os("ISSAC_DATA_DIR") {
            Some(path) => PathBuf::from(path),
            None if development => root.join(".dev/profile"),
            None => app.path().app_data_dir()?,
        };
        let managed_knowledge = app
            .path()
            .app_local_data_dir()?
            .join("knowledge/knowledge.db");
        let knowledge_override = env::var_os("ISSAC_KNOWLEDGE_DB").map(PathBuf::from);
        let development_knowledge = root.join("data/knowledge/knowledge.db");
        let bridge = if development {
            root.join("bridge/isaac-agent-bridge")
        } else {
            app.path().resource_dir()?.join("bridge/isaac-agent-bridge")
        };
        let backend = if development {
            root.join("backend")
        } else {
            app.path().resource_dir()?.join("backend")
        };
        Ok(Self {
            data,
            managed_knowledge,
            knowledge_override,
            development_knowledge,
            bridge,
            backend,
            development,
        })
    }

    pub fn knowledge(&self) -> &Path {
        if let Some(path) = &self.knowledge_override {
            return path;
        }
        if self.development && !self.managed_knowledge.is_file() {
            return &self.development_knowledge;
        }
        &self.managed_knowledge
    }

    pub fn artwork(&self) -> Value {
        let dice = fs::read(self.data.join("d6.png"))
            .ok()
            .filter(|data| load_from_memory_with_format(data, ImageFormat::Png).is_ok());
        let player = fs::read(self.data.join("isaac.png"))
            .ok()
            .and_then(|data| load_from_memory_with_format(&data, ImageFormat::Png).ok())
            .and_then(|image| {
                if image.width() < 32 || image.height() < 32 {
                    return None;
                }
                let mut png = Cursor::new(Vec::new());
                image
                    .crop_imm(0, 0, 32, 32)
                    .write_to(&mut png, ImageFormat::Png)
                    .ok()?;
                Some(data_url(&png.into_inner()))
            });
        json!({
            "dice": data_url(dice.as_deref().unwrap_or(ICON)),
            "player": player.unwrap_or_else(|| data_url(DEFAULT_PLAYER_AVATAR)),
            "agent": data_url(AGENT_AVATAR)
        })
    }
}

fn data_url(data: &[u8]) -> String {
    format!("data:image/png;base64,{}", STANDARD.encode(data))
}
