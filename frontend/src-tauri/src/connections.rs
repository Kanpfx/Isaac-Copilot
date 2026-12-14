use std::{
    collections::{HashMap, HashSet},
    env, fs,
    io::{self, Write},
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::Command,
    sync::OnceLock,
};

use base64::{Engine, engine::general_purpose::STANDARD};
use reqwest::Url;
use serde::{Deserialize, Deserializer, Serialize, de::DeserializeOwned};
use serde_json::{Map, Value, json};
use uuid::Uuid;

use crate::windows::{CREATE_NO_WINDOW, protect, unprotect};

const BAD_FILE: &str = "无法读取连接设置文件。";

#[derive(Clone, Copy, Deserialize, Eq, Hash, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Provider {
    Deepseek,
    Openrouter,
    Custom,
}

impl Provider {
    fn base_url(self, value: &str) -> Result<String, String> {
        let url = normalize_base(value)?;
        match self {
            Self::Deepseek if url != "https://api.deepseek.com" => {
                Err("请使用 DeepSeek 官方地址。".into())
            }
            Self::Openrouter if url != "https://openrouter.ai/api/v1" => {
                Err("请使用 OpenRouter 官方地址。".into())
            }
            _ => Ok(url),
        }
    }

    fn backend_provider(self) -> &'static str {
        match self {
            Self::Deepseek => "deepseek",
            Self::Openrouter => "openrouter",
            Self::Custom => "openai",
        }
    }
}

#[derive(Deserialize, Serialize)]
struct Model {
    id: Uuid,
    model: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct Service {
    base_url: String,
    models: Vec<Model>,
    encrypted_key: Option<String>,
}

impl Service {
    fn key(&self) -> Option<String> {
        let bytes = STANDARD.decode(self.encrypted_key.as_deref()?).ok()?;
        let decrypted = unprotect(&bytes)
            .inspect_err(|error| {
                log::warn!(
                    "Credential decryption failed os_error={:?}",
                    error.raw_os_error()
                )
            })
            .ok()?;
        String::from_utf8(decrypted)
            .ok()
            .filter(|key| !key.is_empty())
    }

    fn usable(&self, provider: Provider) -> bool {
        provider.base_url(&self.base_url).is_ok() && self.key().is_some()
    }
}

#[derive(Clone, Copy, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ActiveModel {
    provider: Provider,
    model_id: Uuid,
}

#[derive(Default, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct Settings {
    providers: HashMap<Provider, Service>,
    active_model: Option<ActiveModel>,
}

impl Settings {
    fn active(&self) -> Option<(ActiveModel, &Service, &Model)> {
        let active = self.active_model?;
        let service = self.providers.get(&active.provider)?;
        let model = service
            .models
            .iter()
            .find(|model| model.id == active.model_id)?;
        Some((active, service, model))
    }

    fn running_model(&self) -> Option<RunningModel> {
        let (selection, service, model) = self.active()?;
        if !service.usable(selection.provider) {
            return None;
        }
        Some(RunningModel {
            selection,
            base_url: service.base_url.clone(),
            model: model.model.clone(),
            encrypted_key: service.encrypted_key.clone(),
        })
    }
}

#[derive(PartialEq)]
struct RunningModel {
    selection: ActiveModel,
    base_url: String,
    model: String,
    encrypted_key: Option<String>,
}

impl RunningModel {
    fn identity(&self) -> (ActiveModel, &str, &str) {
        (self.selection, &self.base_url, &self.model)
    }
}

#[derive(Default, Deserialize, Serialize)]
pub struct Game {
    #[serde(default)]
    directory: String,
}

#[derive(Default, Deserialize, Serialize)]
struct GameSettings {
    #[serde(default)]
    game: Game,
    #[serde(flatten)]
    other: Map<String, Value>,
}

#[derive(Default)]
enum KeyEdit {
    #[default]
    Keep,
    Clear,
    Replace(String),
}

fn key_edit<'de, D: Deserializer<'de>>(deserializer: D) -> Result<KeyEdit, D::Error> {
    Ok(match Option::<String>::deserialize(deserializer)? {
        Some(key) => KeyEdit::Replace(key),
        None => KeyEdit::Clear,
    })
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceEdit {
    base_url: String,
    models: Vec<Model>,
    #[serde(default, deserialize_with = "key_edit")]
    api_key: KeyEdit,
}

#[derive(Deserialize)]
#[serde(
    tag = "section",
    rename_all = "kebab-case",
    rename_all_fields = "camelCase"
)]
pub enum Update {
    Provider {
        provider: Provider,
        config: ServiceEdit,
    },
    ActiveModel {
        model: ActiveModel,
    },
    Game {
        game: Game,
    },
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Probe {
    provider: Provider,
    base_url: String,
    model: String,
    #[serde(default, deserialize_with = "key_edit")]
    api_key: KeyEdit,
}

pub struct Launch {
    pub env: Vec<(String, String)>,
    pub game_bridge: Option<PathBuf>,
    pub game_variant: Option<&'static str>,
}

pub struct SavedUpdate {
    pub settings: Value,
    pub model_changed: bool,
    pub reload: bool,
}

pub struct Connections {
    model_file: PathBuf,
    game_file: PathBuf,
    steam: OnceLock<PathBuf>,
}

impl Connections {
    pub fn new(data_dir: &Path) -> Self {
        Self {
            model_file: data_dir.join("model-providers.json"),
            game_file: data_dir.join("connections.json"),
            steam: OnceLock::new(),
        }
    }

    pub fn load(&self) -> Result<Value, String> {
        let settings = read_file(&self.model_file)?;
        let game: GameSettings = read_file(&self.game_file)?;
        Ok(self.public(&settings, &game.game))
    }

    fn public(&self, settings: &Settings, game: &Game) -> Value {
        let providers: HashMap<_, _> = settings
            .providers
            .iter()
            .map(|(provider, service)| {
                (
                    *provider,
                    json!({
                        "baseUrl": service.base_url,
                        "models": service.models,
                        "hasApiKey": service.key().is_some()
                    }),
                )
            })
            .collect();
        let active = settings
            .active()
            .filter(|(selection, service, _)| service.usable(selection.provider))
            .map(|(selection, _, _)| selection);
        json!({
            "providers": providers,
            "activeModel": active,
            "game": {
                "directory": game.directory,
                "defaultDirectory": self.steam.get_or_init(find_steam_game)
            }
        })
    }

    pub fn launch(&self) -> Result<Launch, String> {
        let settings: Settings = read_file(&self.model_file)?;
        let game: GameSettings = read_file(&self.game_file)?;
        let active = settings.active().and_then(|(selection, service, model)| {
            Some((
                selection.provider.backend_provider(),
                selection.provider.base_url(&service.base_url).ok()?,
                model.model.as_str(),
                service.key()?,
            ))
        });
        let (provider, base_url, model, key) =
            active.unwrap_or(("deepseek", String::new(), "", String::new()));
        let prefix = provider.to_uppercase();
        let directory = self.resolve_game_directory(&game.game);
        let game_bridge = valid_game_directory(&directory)
            .then(|| directory.join("data").join("isaac-agent-bridge"));
        let game_variant = game_bridge
            .as_ref()
            .and_then(|_| directory_variant(&directory));
        Ok(Launch {
            env: vec![
                ("ISSAC_MODEL_PROVIDER".into(), provider.into()),
                (format!("{prefix}_BASE_URL"), base_url),
                (format!("{prefix}_MODEL"), model.into()),
                (format!("{prefix}_API_KEY"), key),
                ("DEEPSEEK_WEB_SEARCH".into(), "false".into()),
            ],
            game_bridge,
            game_variant,
        })
    }

    pub fn game_directory(&self) -> Result<PathBuf, String> {
        let settings: GameSettings = read_file(&self.game_file)?;
        Ok(self.resolve_game_directory(&settings.game))
    }

    fn resolve_game_directory(&self, game: &Game) -> PathBuf {
        if game.directory.is_empty() {
            self.steam.get_or_init(find_steam_game).clone()
        } else {
            PathBuf::from(game.directory.replace('/', r"\"))
        }
    }

    pub fn resolve_probe(&self, mut probe: Probe) -> Result<Value, String> {
        let base_url = probe.provider.base_url(&probe.base_url)?;
        trim_field(&mut probe.model, 200, false)?;
        let api_key = match probe.api_key {
            KeyEdit::Keep => {
                let settings: Settings = read_file(&self.model_file)?;
                settings
                    .providers
                    .get(&probe.provider)
                    .filter(|service| service.base_url == base_url)
                    .and_then(Service::key)
            }
            KeyEdit::Clear => None,
            KeyEdit::Replace(mut key) => {
                trim_field(&mut key, 4096, false)?;
                Some(key)
            }
        };
        let key = api_key.ok_or("请填写此 Base URL 对应的 API Key。")?;
        Ok(json!({
            "provider": probe.provider.backend_provider(),
            "base_url": base_url, "model": probe.model, "api_key": key
        }))
    }

    pub fn save(&self, update: Update) -> Result<SavedUpdate, String> {
        let mut settings: Settings = read_file(&self.model_file)?;
        let mut game_settings: GameSettings = read_file(&self.game_file)?;
        if let Update::Game { mut game } = update {
            trim_field(&mut game.directory, 4096, true)?;
            game.directory = game.directory.replace('/', r"\");
            if !game.directory.is_empty() && !valid_game_directory(Path::new(&game.directory)) {
                return Err("请选择包含 isaac-ng.exe 的游戏安装目录。".into());
            }
            game_settings.game = game;
            write_file(&self.game_file, &game_settings)?;
            return Ok(SavedUpdate {
                settings: self.public(&settings, &game_settings.game),
                model_changed: false,
                reload: true,
            });
        }

        let before = settings.running_model();
        match update {
            Update::Provider { provider, config } => edit_service(&mut settings, provider, config)?,
            Update::ActiveModel { model } => {
                let service = settings
                    .providers
                    .get(&model.provider)
                    .filter(|service| service.models.iter().any(|item| item.id == model.model_id))
                    .ok_or("找不到该模型。")?;
                model.provider.base_url(&service.base_url)?;
                if service.key().is_none() {
                    return Err("请先配置该供应商的 API Key。".into());
                }
                settings.active_model = Some(model);
            }
            Update::Game { .. } => unreachable!(),
        }

        let after = settings.running_model();
        let model_changed = before.as_ref().map(RunningModel::identity)
            != after.as_ref().map(RunningModel::identity);
        let reload = before != after;
        write_file(&self.model_file, &settings)?;
        Ok(SavedUpdate {
            settings: self.public(&settings, &game_settings.game),
            model_changed,
            reload,
        })
    }
}

fn edit_service(
    settings: &mut Settings,
    provider: Provider,
    mut config: ServiceEdit,
) -> Result<(), String> {
    let base_url = provider.base_url(&config.base_url)?;
    let mut ids = HashSet::new();
    let mut names = HashSet::new();
    for model in &mut config.models {
        trim_field(&mut model.model, 200, false)?;
        if !ids.insert(model.id) || !names.insert(model.model.as_str()) {
            return Err("同一供应商中的模型 ID 不能重复。".into());
        }
    }
    let active_here = settings
        .active_model
        .filter(|model| model.provider == provider);
    if active_here.is_some_and(|active| !ids.contains(&active.model_id)) {
        return Err("请先选择其他模型，再删除当前模型。".into());
    }

    let previous = settings.providers.get(&provider);
    let encrypted_key = match config.api_key {
        KeyEdit::Keep => match previous {
            Some(service) if service.encrypted_key.is_some() && base_url != service.base_url => {
                return Err("地址已更改，请填写对应的 API Key 或清除原密钥。".into());
            }
            Some(service) => service.encrypted_key.clone(),
            None => None,
        },
        KeyEdit::Clear => None,
        KeyEdit::Replace(mut key) => {
            trim_field(&mut key, 4096, false)?;
            let encrypted = protect(key.as_bytes()).map_err(|error| {
                log::warn!(
                    "Credential encryption failed os_error={:?}",
                    error.raw_os_error()
                );
                "无法访问系统加密存储。"
            })?;
            Some(STANDARD.encode(encrypted))
        }
    };
    let service = Service {
        base_url,
        models: config.models,
        encrypted_key,
    };

    if active_here.is_some() && service.encrypted_key.is_none() {
        settings.active_model = None;
    } else if settings.active_model.is_none()
        && service.usable(provider)
        && !settings
            .providers
            .iter()
            .any(|(provider, service)| !service.models.is_empty() && service.usable(*provider))
        && let Some(first) = service.models.first()
    {
        settings.active_model = Some(ActiveModel {
            provider,
            model_id: first.id,
        });
    }
    settings.providers.insert(provider, service);
    Ok(())
}

fn normalize_base(value: &str) -> Result<String, String> {
    let value = value.trim();
    let bad = "请输入有效的 HTTP 或 HTTPS 基础地址。";
    if value.len() > 2048
        || !value.split_once("://").is_some_and(|(scheme, _)| {
            scheme.eq_ignore_ascii_case("https") || scheme.eq_ignore_ascii_case("http")
        })
    {
        return Err(bad.into());
    }
    let url = Url::parse(value).map_err(|_| bad)?;
    if !url.username().is_empty()
        || url.password().is_some()
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err(bad.into());
    }
    if url.scheme() != "https"
        && !matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"))
    {
        return Err("远程模型服务必须使用 HTTPS，本机回环地址可使用 HTTP。".into());
    }
    let mut path = url.path().trim_end_matches('/');
    while let Some(prefix) = path.strip_suffix("/completions") {
        let Some(base) = prefix.trim_end_matches('/').strip_suffix("/chat") else {
            break;
        };
        path = base.trim_end_matches('/');
    }
    Ok(url.origin().ascii_serialization() + path)
}

fn trim_field(value: &mut String, max: usize, allow_empty: bool) -> Result<(), String> {
    let trimmed = value.trim();
    if (!allow_empty && trimmed.is_empty())
        || trimmed.encode_utf16().count() > max
        || trimmed.contains('\0')
    {
        return Err("请检查填写的连接配置。".into());
    }
    *value = trimmed.into();
    Ok(())
}

fn read_file<T: Default + DeserializeOwned>(path: &Path) -> Result<T, String> {
    match fs::read(path) {
        Ok(bytes) => serde_json::from_slice(&bytes).map_err(|_| BAD_FILE.into()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(T::default()),
        Err(_) => Err(BAD_FILE.into()),
    }
}

fn write_file(path: &Path, data: &impl Serialize) -> Result<(), String> {
    let directory = path.parent().ok_or("无法保存连接设置。")?;
    let temporary = directory.join(format!(".connections-{}.tmp", Uuid::new_v4()));
    let result = (|| -> io::Result<()> {
        fs::create_dir_all(directory)?;
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&temporary)?;
        serde_json::to_writer_pretty(&mut file, data)?;
        file.write_all(b"\n")?;
        file.sync_all()?;
        drop(file);
        fs::rename(&temporary, path)
    })();
    if result.is_err() {
        let _ = fs::remove_file(temporary);
    }
    result.map_err(|_| "无法保存连接设置。".into())
}

fn registered_steam_root() -> Option<PathBuf> {
    for args in [
        &["query", r"HKCU\Software\Valve\Steam", "/v", "SteamPath"][..],
        &[
            "query",
            r"HKLM\Software\Valve\Steam",
            "/v",
            "InstallPath",
            "/reg:32",
        ][..],
    ] {
        if let Ok(output) = Command::new("reg.exe")
            .args(args)
            .creation_flags(CREATE_NO_WINDOW)
            .output()
        {
            let output = String::from_utf8_lossy(&output.stdout);
            if let Some(path) = output
                .lines()
                .find_map(|line| line.split_once("REG_SZ").map(|(_, path)| path.trim()))
            {
                return Some(PathBuf::from(path.replace('/', r"\")));
            }
        }
    }
    None
}

pub(super) fn valid_game_directory(path: &Path) -> bool {
    path.is_absolute() && path.join("isaac-ng.exe").is_file()
}

fn directory_variant(path: &Path) -> Option<&'static str> {
    let name = path.file_name()?.to_string_lossy().to_ascii_lowercase();
    if ["repentance+", "repentance plus", "忏悔+"]
        .iter()
        .any(|suffix| name.ends_with(suffix))
    {
        Some("repentance_plus")
    } else if name.ends_with("repentance") || name.ends_with("忏悔") {
        Some("repentance")
    } else {
        None
    }
}

fn find_steam_game() -> PathBuf {
    let program_files = env::var_os("ProgramFiles(x86)")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(r"C:\Program Files (x86)"));
    let mut repentance = None;
    let mut standard = None;
    let mut scanned = HashSet::new();
    for root in registered_steam_root()
        .into_iter()
        .chain([program_files.join("Steam")])
    {
        let manifest = fs::read_to_string(root.join("steamapps").join("libraryfolders.vdf"))
            .unwrap_or_default();
        let libraries = manifest.lines().filter_map(|line| {
            let mut values = line.split('"');
            if values.nth(1)? != "path" {
                return None;
            }
            Some(PathBuf::from(
                values.nth(1)?.replace(r"\\", r"\").replace('/', r"\"),
            ))
        });
        for library in std::iter::once(root).chain(libraries) {
            if !scanned.insert(library.clone()) {
                continue;
            }
            let games = library.join("steamapps").join("common");
            let default = games.join("The Binding of Isaac Rebirth");
            if standard.is_none() && valid_game_directory(&default) {
                standard = Some(default);
            }
            if let Ok(entries) = fs::read_dir(games) {
                for entry in entries.flatten() {
                    let path = entry.path();
                    match directory_variant(&path) {
                        Some("repentance_plus") if valid_game_directory(&path) => return path,
                        Some("repentance")
                            if repentance.is_none() && valid_game_directory(&path) =>
                        {
                            repentance = Some(path);
                        }
                        _ => {}
                    }
                }
            }
        }
    }
    repentance.or(standard).unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn recognizes_the_version_from_the_final_windows_path_component() {
        assert_eq!(
            directory_variant(Path::new(
                r"C:/Steam Library\The Binding of Isaac Repentance+\"
            )),
            Some("repentance_plus")
        );
        assert_eq!(
            directory_variant(Path::new(r"\\server\Steam Library\ISAAC REPENTANCE")),
            Some("repentance")
        );
        assert_eq!(
            directory_variant(Path::new(r"D:\忏悔+\The Binding of Isaac Rebirth")),
            None
        );
    }

    #[test]
    fn normalizes_endpoints_and_binds_official_slots_to_their_services() {
        assert_eq!(
            Provider::Deepseek
                .base_url("https://API.DEEPSEEK.COM/chat/completions/")
                .unwrap(),
            "https://api.deepseek.com"
        );
        assert!(
            Provider::Deepseek
                .base_url("https://api.deepseek.com.other.example")
                .is_err()
        );
        assert!(
            Provider::Openrouter
                .base_url("https://api.deepseek.com")
                .is_err()
        );
        assert_eq!(
            Provider::Custom
                .base_url("https://example.com/api/v1//chat//completions/")
                .unwrap(),
            "https://example.com/api/v1"
        );
        assert!(Provider::Custom.base_url("http://example.com/v1").is_err());
        assert!(Provider::Custom.base_url("http://[::1]:1234/v1").is_ok());
        assert!(
            Provider::Custom
                .base_url("https://api.deepseek.com@elsewhere.com")
                .is_err()
        );
    }

    #[test]
    fn stores_one_service_per_provider_and_preserves_the_active_model_on_rename() {
        let mut settings = Settings::default();
        let id = Uuid::new_v4();
        let edit = |models, api_key| ServiceEdit {
            base_url: "https://api.deepseek.com".into(),
            models,
            api_key,
        };
        let named = |name: &str| Model {
            id,
            model: name.into(),
        };
        edit_service(
            &mut settings,
            Provider::Deepseek,
            edit(
                vec![named("deepseek-flash")],
                KeyEdit::Replace("fixture".into()),
            ),
        )
        .unwrap();
        edit_service(
            &mut settings,
            Provider::Deepseek,
            edit(vec![named("deepseek-v4-pro")], KeyEdit::Keep),
        )
        .unwrap();
        assert_eq!(settings.providers.len(), 1);
        assert_eq!(settings.active_model.unwrap().model_id, id);
        assert_eq!(settings.active().unwrap().2.model, "deepseek-v4-pro");
        assert!(
            edit_service(
                &mut settings,
                Provider::Deepseek,
                edit(vec![], KeyEdit::Keep)
            )
            .is_err()
        );

        let disk = serde_json::to_value(&settings).unwrap();
        assert_eq!(
            disk["providers"]["deepseek"]["models"][0]["model"],
            "deepseek-v4-pro"
        );
        assert_ne!(disk["providers"]["deepseek"]["encryptedKey"], "fixture");
        let reloaded: Settings = serde_json::from_value(disk).unwrap();
        assert_eq!(reloaded.active().unwrap().2.model, "deepseek-v4-pro");
    }
}
