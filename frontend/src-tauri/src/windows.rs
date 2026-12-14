use std::{
    cell::Cell,
    ffi::c_void,
    mem::{MaybeUninit, size_of},
    path::Path,
    ptr::{null, null_mut},
    slice,
    sync::{
        OnceLock,
        atomic::{AtomicIsize, AtomicU16, Ordering::Relaxed},
    },
};

use tauri::{AppHandle, Emitter};
use windows_sys::Win32::{
    Foundation::{CloseHandle, HWND, LPARAM, LRESULT, LocalFree, WPARAM},
    Security::Cryptography::{
        CRYPT_INTEGER_BLOB, CRYPTPROTECT_UI_FORBIDDEN, CryptProtectData, CryptUnprotectData,
    },
    System::{
        LibraryLoader::GetModuleHandleW,
        Threading::{OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION, QueryFullProcessImageNameW},
    },
    UI::{
        Input::{
            GetRawInputData,
            KeyboardAndMouse::{GetAsyncKeyState, VK_CONTROL, VK_LWIN, VK_MENU, VK_RWIN, VK_SHIFT},
            RAWINPUT, RAWINPUTDEVICE, RAWINPUTHEADER, RID_INPUT, RIDEV_INPUTSINK, RIM_TYPEKEYBOARD,
            RegisterRawInputDevices,
        },
        WindowsAndMessaging::{
            CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetForegroundWindow,
            GetMessageW, GetWindowThreadProcessId, HWND_MESSAGE, KillTimer, MSG, PostMessageW,
            PostQuitMessage, RegisterClassW, SetTimer, WM_CANCELMODE, WM_CLOSE, WM_DESTROY,
            WM_INPUT, WM_TIMER, WNDCLASSW,
        },
    },
};

pub const CREATE_NO_WINDOW: u32 = 0x08000000;

pub fn protect(data: &[u8]) -> std::io::Result<Vec<u8>> {
    crypt(data, true)
}

pub fn unprotect(data: &[u8]) -> std::io::Result<Vec<u8>> {
    crypt(data, false)
}

fn crypt(data: &[u8], encrypt: bool) -> std::io::Result<Vec<u8>> {
    let input = CRYPT_INTEGER_BLOB {
        cbData: data.len() as u32,
        pbData: data.as_ptr().cast_mut(),
    };
    let mut output = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: null_mut(),
    };
    // DPAPI allocates the result with LocalAlloc and binds it to the current Windows user.
    unsafe {
        let succeeded = if encrypt {
            CryptProtectData(
                &input,
                null(),
                null(),
                null_mut(),
                null(),
                CRYPTPROTECT_UI_FORBIDDEN,
                &mut output,
            )
        } else {
            CryptUnprotectData(
                &input,
                null_mut(),
                null(),
                null_mut(),
                null(),
                CRYPTPROTECT_UI_FORBIDDEN,
                &mut output,
            )
        };
        if succeeded == 0 {
            return Err(std::io::Error::last_os_error());
        }
        let bytes = slice::from_raw_parts(output.pbData, output.cbData as usize).to_vec();
        LocalFree(output.pbData.cast::<c_void>());
        Ok(bytes)
    }
}

struct Voice {
    app: AppHandle,
    key: AtomicU16,
    window: AtomicIsize,
}

static VOICE: OnceLock<Voice> = OnceLock::new();
thread_local! { static PRESSED: Cell<u16> = const { Cell::new(0) }; }

pub fn start_voice(app: AppHandle) {
    if VOICE
        .set(Voice {
            app,
            key: AtomicU16::new(0),
            window: AtomicIsize::new(0),
        })
        .is_ok()
    {
        std::thread::spawn(|| {
            if let Err(error) = listen_for_voice_key() {
                log::warn!("Could not register voice input: {error}");
            }
        });
    }
}

pub fn configure_voice(key: Option<&str>) {
    if let Some(voice) = VOICE.get() {
        let new = key.and_then(virtual_key).unwrap_or(0);
        if voice.key.swap(new, Relaxed) != new {
            post_voice(WM_CANCELMODE);
        }
    }
}

pub fn stop_voice() {
    configure_voice(None);
    post_voice(WM_CLOSE);
}

fn post_voice(message: u32) {
    if let Some(voice) = VOICE.get() {
        let window = voice.window.load(Relaxed) as HWND;
        if !window.is_null() {
            unsafe {
                PostMessageW(window, message, 0, 0);
            }
        }
    }
}

fn virtual_key(key: &str) -> Option<u16> {
    if let [letter @ (b'A'..=b'Z' | b'0'..=b'9')] = key.as_bytes() {
        return Some(u16::from(*letter));
    }
    let number = key.strip_prefix('F')?.parse::<u16>().ok()?;
    (1..=12).contains(&number).then_some(0x6f + number)
}

fn listen_for_voice_key() -> std::io::Result<()> {
    let name: Vec<u16> = "IssacVoiceInput\0".encode_utf16().collect();
    // A message-only window receives input without taking focus or consuming the game's keys.
    unsafe {
        let instance = GetModuleHandleW(null());
        let class = WNDCLASSW {
            hInstance: instance,
            lpfnWndProc: Some(window_proc),
            lpszClassName: name.as_ptr(),
            ..std::mem::zeroed()
        };
        if RegisterClassW(&class) == 0 {
            return Err(std::io::Error::last_os_error());
        }
        let window = CreateWindowExW(
            0,
            name.as_ptr(),
            null(),
            0,
            0,
            0,
            0,
            0,
            HWND_MESSAGE,
            null_mut(),
            instance,
            null(),
        );
        if window.is_null() {
            return Err(std::io::Error::last_os_error());
        }
        let device = RAWINPUTDEVICE {
            usUsagePage: 1,
            usUsage: 6,
            dwFlags: RIDEV_INPUTSINK,
            hwndTarget: window,
        };
        if RegisterRawInputDevices(&device, 1, size_of::<RAWINPUTDEVICE>() as u32) == 0 {
            let error = std::io::Error::last_os_error();
            DestroyWindow(window);
            return Err(error);
        }
        if let Some(voice) = VOICE.get() {
            voice.window.store(window as isize, Relaxed);
        }
        let mut message: MSG = std::mem::zeroed();
        while GetMessageW(&mut message, null_mut(), 0, 0) > 0 {
            DispatchMessageW(&message);
        }
    }
    Ok(())
}

const FOCUS_TIMER: usize = 1;

unsafe extern "system" fn window_proc(
    window: HWND,
    message: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match message {
        WM_INPUT => read_keyboard(window, lparam),
        WM_CANCELMODE => finish_key(window, "cancel"),
        WM_TIMER if wparam == FOCUS_TIMER && !foreground_is_supported() => {
            finish_key(window, "cancel")
        }
        WM_DESTROY => {
            if let Some(voice) = VOICE.get() {
                voice.window.store(0, Relaxed);
            }
            unsafe {
                PostQuitMessage(0);
            }
            return 0;
        }
        _ => {}
    }
    unsafe { DefWindowProcW(window, message, wparam, lparam) }
}

fn read_keyboard(window: HWND, input: LPARAM) {
    let Some(voice) = VOICE.get() else {
        return;
    };
    let key = voice.key.load(Relaxed);
    if key == 0 {
        return;
    }
    let mut data = MaybeUninit::<RAWINPUT>::uninit();
    let mut length = size_of::<RAWINPUT>() as u32;
    let read = unsafe {
        GetRawInputData(
            input as _,
            RID_INPUT,
            data.as_mut_ptr().cast(),
            &mut length,
            size_of::<RAWINPUTHEADER>() as u32,
        )
    };
    if read == u32::MAX
        || read
            < (size_of::<RAWINPUTHEADER>()
                + size_of::<windows_sys::Win32::UI::Input::RAWKEYBOARD>()) as u32
    {
        return;
    }
    // Only the initialized header and keyboard record are read from the RAWINPUT union.
    let keyboard = unsafe {
        if (*data.as_ptr()).header.dwType != RIM_TYPEKEYBOARD {
            return;
        }
        (*data.as_ptr()).data.keyboard
    };
    let pressed = PRESSED.get();
    if keyboard.Flags & 1 != 0 {
        if keyboard.VKey == pressed {
            finish_key(
                window,
                if foreground_is_supported() {
                    "up"
                } else {
                    "cancel"
                },
            );
        }
        return;
    }
    if keyboard.VKey == key && pressed == 0 && !modifiers_pressed() && foreground_is_supported() {
        PRESSED.set(key);
        unsafe {
            SetTimer(window, FOCUS_TIMER, 150, None);
        }
        let _ = voice.app.emit_to("main", "voice-key", "down");
    }
}

fn finish_key(window: HWND, event: &'static str) {
    if PRESSED.replace(0) != 0 {
        unsafe {
            KillTimer(window, FOCUS_TIMER);
        }
        if let Some(voice) = VOICE.get() {
            let _ = voice.app.emit_to("main", "voice-key", event);
        }
    }
}

fn modifiers_pressed() -> bool {
    [VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN]
        .into_iter()
        .any(|key| unsafe { GetAsyncKeyState(i32::from(key)) < 0 })
}

fn foreground_is_supported() -> bool {
    unsafe {
        let mut pid = 0;
        GetWindowThreadProcessId(GetForegroundWindow(), &mut pid);
        if pid == std::process::id() {
            return true;
        }
        if pid == 0 {
            return false;
        }
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if process.is_null() {
            return false;
        }
        let mut path = [0u16; 1024];
        let mut len = path.len() as u32;
        let succeeded = QueryFullProcessImageNameW(process, 0, path.as_mut_ptr(), &mut len);
        CloseHandle(process);
        succeeded != 0
            && Path::new(&String::from_utf16_lossy(&path[..len as usize]))
                .file_name()
                .is_some_and(|file| file.eq_ignore_ascii_case("isaac-ng.exe"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn supported_keys_and_credentials_round_trip() {
        assert_eq!(virtual_key("F12"), Some(0x7b));
        assert_eq!(virtual_key("F"), Some(0x46));
        assert_eq!(virtual_key("8"), Some(0x38));
        assert_eq!(virtual_key("Ctrl+F"), None);
        let encrypted = protect(b"test-credential").unwrap();
        assert_ne!(encrypted, b"test-credential");
        assert_eq!(unprotect(&encrypted).unwrap(), b"test-credential");
    }
}
