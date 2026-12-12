use std::{
    fs, io,
    path::{Path, PathBuf},
};

use serde::Serialize;
use uuid::Uuid;

use crate::connections::valid_game_directory;

const DIRECTORY: &str = "isaac-agent-bridge";
const FILES: [&str; 2] = ["main.lua", "metadata.xml"];

#[derive(Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) enum ModStatus {
    Unconfigured,
    Missing,
    Installed,
    Update,
    Conflict,
}

#[derive(Serialize)]
pub(super) struct GameMod {
    directory: PathBuf,
    status: ModStatus,
}

fn mod_target(game: &Path) -> Result<PathBuf, String> {
    let root = game.canonicalize().map_err(|_| "无法打开游戏目录。")?;
    let mods = root.join("mods");
    let mods = match mods.canonicalize() {
        Ok(path) if path.starts_with(&root) && path != root && path.is_dir() => path,
        Ok(_) => return Err("Mods 目录不在所选游戏目录内。".into()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => mods,
        Err(_) => return Err("无法访问游戏的 Mods 目录。".into()),
    };
    Ok(mods.join(DIRECTORY))
}

fn bundled_files(source: &Path) -> Result<[Vec<u8>; 2], String> {
    let read = |name| fs::read(source.join(name)).map_err(|_| "应用附带的 Bridge 文件缺失。");
    Ok([read(FILES[0])?, read(FILES[1])?])
}

fn installed_files(target: &Path) -> io::Result<[Option<Vec<u8>>; 2]> {
    let read = |name| {
        let path = target.join(name);
        match path.symlink_metadata() {
            Ok(metadata) if metadata.is_file() => fs::read(path).map(Some),
            Ok(_) => Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Invalid Bridge file",
            )),
            Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
            Err(error) => Err(error),
        }
    };
    Ok([read(FILES[0])?, read(FILES[1])?])
}

fn classify(target: &Path, bundled: &[Vec<u8>; 2]) -> Result<ModStatus, String> {
    match target.symlink_metadata() {
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(ModStatus::Missing),
        Ok(metadata) if !metadata.is_dir() || metadata.file_type().is_symlink() => {
            return Ok(ModStatus::Conflict);
        }
        Err(_) => return Err("无法读取 Bridge 安装状态。".into()),
        _ => {}
    }
    if !target.canonicalize().is_ok_and(|path| {
        path.parent() == target.parent()
            && path
                .file_name()
                .is_some_and(|name| name.eq_ignore_ascii_case(DIRECTORY))
    }) {
        return Ok(ModStatus::Conflict);
    }
    let installed = match installed_files(target) {
        Ok(files) => files,
        Err(error) if error.kind() == io::ErrorKind::InvalidData => return Ok(ModStatus::Conflict),
        Err(_) => return Err("无法读取 Bridge 安装状态。".into()),
    };
    if installed
        .iter()
        .zip(bundled)
        .all(|(actual, expected)| actual.as_ref() == Some(expected))
    {
        return Ok(ModStatus::Installed);
    }
    let owned = installed[1]
        .as_deref()
        .and_then(|xml| std::str::from_utf8(xml).ok())
        .and_then(|xml| xml.split_once("<directory>"))
        .and_then(|(_, value)| value.split_once("</directory>"))
        .is_some_and(|(value, _)| value.trim() == DIRECTORY);
    Ok(if owned {
        ModStatus::Update
    } else {
        ModStatus::Conflict
    })
}

pub(super) fn mod_status(game: &Path, source: &Path) -> Result<GameMod, String> {
    if !valid_game_directory(game) {
        return Ok(GameMod {
            directory: game.to_owned(),
            status: ModStatus::Unconfigured,
        });
    }
    let target = mod_target(game)?;
    let status = classify(&target, &bundled_files(source)?)?;
    Ok(GameMod {
        directory: game.to_owned(),
        status,
    })
}

fn write_bridge(target: &Path, bundled: &[Vec<u8>; 2], update: bool) -> io::Result<()> {
    let mods = target.parent().expect("Bridge has a parent");
    fs::create_dir_all(mods)?;
    let staging = mods.join(format!(".isaac-agent-bridge-{}", Uuid::new_v4().simple()));
    fs::create_dir(&staging)?;
    let backup = staging.join("main.lua.previous");
    let mut keep_backup = false;
    let result = (|| {
        for (name, contents) in FILES.iter().zip(bundled) {
            fs::write(staging.join(name), contents)?;
        }
        if !update {
            return fs::rename(&staging, target);
        }
        let original = installed_files(target)?;
        if let Some(contents) = &original[0] {
            fs::write(&backup, contents)?;
        }
        let main = target.join(FILES[0]);
        fs::rename(staging.join(FILES[0]), &main)?;
        if let Err(error) = fs::rename(staging.join(FILES[1]), target.join(FILES[1])) {
            if original[0].is_some() {
                if fs::rename(&backup, &main).is_err() {
                    keep_backup = true;
                    return Err(io::Error::other(format!(
                        "旧文件已保留在 {}。",
                        backup.display()
                    )));
                }
            } else {
                fs::remove_file(&main)?;
            }
            return Err(error);
        }
        Ok(())
    })();
    for name in FILES {
        let _ = fs::remove_file(staging.join(name));
    }
    if !keep_backup {
        let _ = fs::remove_file(backup);
    }
    let _ = fs::remove_dir(staging);
    result
}

pub(super) fn install_mod(game: &Path, source: &Path) -> Result<GameMod, String> {
    if !valid_game_directory(game) {
        return Err("请先选择包含 isaac-ng.exe 的游戏目录。".into());
    }
    let target = mod_target(game)?;
    let bundled = bundled_files(source)?;
    let status = classify(&target, &bundled)?;
    match status {
        ModStatus::Conflict => return Err("存在无法识别的同名 Mod，请先检查该目录。".into()),
        ModStatus::Missing | ModStatus::Update => {
            write_bridge(&target, &bundled, status == ModStatus::Update).map_err(|error| {
                format!("无法写入 Mods 目录，请检查权限或退出游戏后重试（{error}）。")
            })?;
        }
        _ => {}
    }
    Ok(GameMod {
        directory: game.to_owned(),
        status: ModStatus::Installed,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn installs_and_updates_only_the_bridge() {
        let root =
            std::env::temp_dir().join(format!("issac-bridge-test-{}", Uuid::new_v4().simple()));
        let game = root.join("game");
        let bundle = root.join("bundle");
        fs::create_dir_all(&game).unwrap();
        fs::create_dir_all(&bundle).unwrap();
        fs::write(game.join("isaac-ng.exe"), "").unwrap();
        fs::write(bundle.join("main.lua"), "old bridge").unwrap();
        fs::write(
            bundle.join("metadata.xml"),
            "<directory>isaac-agent-bridge</directory>",
        )
        .unwrap();

        assert!(mod_status(&game, &bundle).unwrap().status == ModStatus::Missing);
        assert!(install_mod(&game, &bundle).unwrap().status == ModStatus::Installed);
        assert!(install_mod(&game, &bundle).unwrap().status == ModStatus::Installed);

        let installed = game.join("mods").join(DIRECTORY);
        fs::write(installed.join("notes.txt"), "preserved").unwrap();
        fs::write(bundle.join("main.lua"), "new bridge").unwrap();
        assert!(mod_status(&game, &bundle).unwrap().status == ModStatus::Update);
        assert!(install_mod(&game, &bundle).unwrap().status == ModStatus::Installed);
        assert_eq!(
            fs::read_to_string(installed.join("main.lua")).unwrap(),
            "new bridge"
        );
        assert_eq!(
            fs::read_to_string(installed.join("notes.txt")).unwrap(),
            "preserved"
        );

        fs::write(
            installed.join("metadata.xml"),
            "<directory>other-mod</directory>",
        )
        .unwrap();
        assert!(mod_status(&game, &bundle).unwrap().status == ModStatus::Conflict);
        assert!(install_mod(&game, &bundle).is_err());
        assert_eq!(
            fs::read_to_string(installed.join("main.lua")).unwrap(),
            "new bridge"
        );
        fs::remove_dir_all(root).unwrap();
    }
}
