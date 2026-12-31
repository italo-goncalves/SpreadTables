//! SpreadTables desktop shell.
//!
//! The Rust side owns the Python kernel process and moves bytes; it never parses data.
//! Frames from the kernel (u32 length + frame on stdout) are forwarded unchanged to the
//! web view through a raw IPC channel; frames from the web view arrive as raw invoke
//! bodies and are written to the kernel's stdin with the same length prefix.

use std::io::{BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;

use tauri::ipc::{Channel, InvokeBody, InvokeResponseBody, Request};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State};

#[derive(Default)]
struct Kernel {
    child: Option<Child>,
    stdin: Option<ChildStdin>,
    channel: Option<Channel<InvokeResponseBody>>,
    starting: bool,
}

type Shared = Arc<Mutex<Kernel>>;

/// Files named on the command line (`spreadtables a.stb b.stb`), handed to the interface
/// once, when it asks after connecting to the kernel. Each opens in its own tab.
struct StartupFiles(Mutex<Vec<String>>);

/// Existing files among `args` (options skipped), made absolute against `cwd`.
fn files_from_args<I: IntoIterator<Item = String>>(args: I, cwd: &Path) -> Vec<String> {
    args.into_iter()
        .filter(|a| !a.starts_with('-'))
        .map(|a| {
            let a = a.strip_prefix("file://").map(str::to_string).unwrap_or(a);
            let p = PathBuf::from(&a);
            if p.is_absolute() { p } else { cwd.join(p) }
        })
        .filter(|p| p.is_file())
        .filter_map(|p| std::fs::canonicalize(p).ok())
        .map(|p| p.to_string_lossy().into_owned())
        .collect()
}

#[tauri::command]
fn startup_files(state: State<'_, StartupFiles>) -> Vec<String> {
    std::mem::take(&mut *state.0.lock().unwrap())
}

/// Where the kernel's Python and its package live.
struct KernelEnv {
    python: PathBuf,
    kernel_dir: PathBuf,
}

fn exists(p: &Path) -> bool {
    p.exists()
}

fn venv_python(env: &Path) -> PathBuf {
    if cfg!(windows) {
        env.join("Scripts").join("python.exe")
    } else {
        env.join("bin").join("python")
    }
}

const UV: &str = if cfg!(windows) { "uv.exe" } else { "uv" };

/// uv: the copy shipped with released builds, then the usual install places and PATH.
fn find_uv(app: &AppHandle) -> Option<PathBuf> {
    let mut candidates = vec![];
    // released builds ship uv next to the app's own executable (externalBin), under a
    // name of its own so it never shadows a uv the user installed
    if let Some(dir) = std::env::current_exe().ok().and_then(|p| p.parent().map(Path::to_path_buf)) {
        candidates.push(dir.join(if cfg!(windows) { "spreadtables-uv.exe" } else { "spreadtables-uv" }));
    }
    if let Ok(res) = app.path().resource_dir() {
        candidates.push(res.join("bin").join(UV));
    }
    if let Ok(home) = app.path().home_dir() {
        candidates.push(home.join(".local").join("bin").join(UV));
        candidates.push(home.join(".cargo").join("bin").join(UV));
    }
    if let Some(path) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&path) {
            candidates.push(dir.join(UV));
        }
    }
    candidates.into_iter().find(|p| p.is_file())
}

/// A command that opens no console window on Windows (the kernel and uv are console programs).
fn quiet(program: &Path) -> Command {
    #[allow(unused_mut)]
    let mut c = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        c.creation_flags(CREATE_NO_WINDOW);
    }
    c
}

/// Resolve (and on first run create) the kernel environment.
///
/// Order: SPREADTABLES_PYTHON; the repository's kernel/.venv (development); an
/// environment in the app data directory, created with uv from the bundled pyproject.
fn resolve_env(app: &AppHandle) -> Result<KernelEnv, String> {
    let dev_kernel = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../kernel");
    let res_kernel = app.path().resource_dir().ok().map(|d| d.join("kernel"));
    let kernel_dir = std::env::var_os("SPREADTABLES_KERNEL_DIR")
        .map(PathBuf::from)
        .or_else(|| if exists(&dev_kernel.join("spreadtables_kernel")) { Some(dev_kernel.clone()) } else { None })
        .or(res_kernel.clone())
        .ok_or("Cannot find the kernel package.")?;

    if let Some(py) = std::env::var_os("SPREADTABLES_PYTHON") {
        return Ok(KernelEnv { python: PathBuf::from(py), kernel_dir });
    }
    let dev_py = venv_python(&dev_kernel.join(".venv"));
    if exists(&dev_py) && kernel_dir == dev_kernel {
        return Ok(KernelEnv { python: dev_py, kernel_dir });
    }
    let data = app.path().app_data_dir().map_err(|e| e.to_string())?;
    let env_dir = data.join("env");
    let py = venv_python(&env_dir);
    if exists(&py) {
        return Ok(KernelEnv { python: py, kernel_dir });
    }
    // first run: create the environment with uv
    let uv = find_uv(app).ok_or(
        "The kernel environment does not exist and uv was not found. Install uv \
         (https://docs.astral.sh/uv/) or set SPREADTABLES_PYTHON to a Python with pandas.",
    )?;
    let _ = app.emit("kernel-setup", "Creating the Python environment (first run only)…");
    std::fs::create_dir_all(&data).map_err(|e| e.to_string())?;
    // uv downloads a Python 3.12 build when the system has none (Windows usually)
    let st = quiet(&uv)
        .args(["venv", "--python", "3.12", "--seed"])
        .arg(&env_dir)
        .status()
        .map_err(|e| e.to_string())?;
    if !st.success() {
        return Err("uv could not create the environment.".into());
    }
    let _ = app.emit("kernel-setup", "Installing pandas, pyarrow and IPython…");
    let st = quiet(&uv)
        .args(["pip", "install", "--python"])
        .arg(&py)
        .arg("-r")
        .arg(kernel_dir.join("pyproject.toml"))
        .status()
        .map_err(|e| e.to_string())?;
    if !st.success() {
        return Err("uv could not install the kernel's packages.".into());
    }
    Ok(KernelEnv { python: py, kernel_dir })
}

fn spawn_kernel(app: &AppHandle, shared: &Shared) -> Result<(), String> {
    let env = resolve_env(app)?;
    let home = app.path().home_dir().unwrap_or_else(|_| PathBuf::from("."));
    let data = app.path().app_data_dir().map_err(|e| e.to_string())?;
    let mut child = quiet(&env.python)
        .args(["-m", "spreadtables_kernel"])
        .env("SPREADTABLES_RECOVERY", data.join("recovery")) // copies of unsaved boards
        .env("PYTHONPATH", &env.kernel_dir)
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .current_dir(home)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| format!("Could not start {}: {e}", env.python.display()))?;
    eprintln!("kernel: started {} (PYTHONPATH={})", env.python.display(), env.kernel_dir.display());
    let stdout = child.stdout.take().ok_or("no stdout")?;
    let stdin = child.stdin.take().ok_or("no stdin")?;
    {
        let mut k = shared.lock().unwrap();
        k.child = Some(child);
        k.stdin = Some(stdin);
    }
    let shared2 = shared.clone();
    let app2 = app.clone();
    thread::spawn(move || {
        let mut r = BufReader::with_capacity(1 << 20, stdout);
        let mut head = [0u8; 4];
        loop {
            if r.read_exact(&mut head).is_err() {
                break;
            }
            let n = u32::from_le_bytes(head) as usize;
            let mut buf = vec![0u8; n];
            if r.read_exact(&mut buf).is_err() {
                break;
            }
            let ch = shared2.lock().unwrap().channel.clone();
            if let Some(ch) = ch {
                let _ = ch.send(InvokeResponseBody::Raw(buf));
            }
        }
        let _ = app2.emit("kernel-state", "lost");
    });
    Ok(())
}

#[tauri::command]
fn kernel_start(app: AppHandle, state: State<'_, Shared>, channel: Channel<InvokeResponseBody>) -> Result<(), String> {
    let shared = state.inner().clone();
    {
        let mut k = shared.lock().unwrap();
        k.channel = Some(channel);
        if k.child.is_some() || k.starting {
            // a reload of the web view: the kernel keeps running; tell the page it is ready
            drop(k);
            let _ = app.emit("kernel-state", "ready");
            return Ok(());
        }
        k.starting = true;
    }
    // environment setup can take a while on first run: do it off the IPC thread
    thread::spawn(move || {
        let r = spawn_kernel(&app, &shared);
        shared.lock().unwrap().starting = false;
        if let Err(e) = r {
            eprintln!("kernel: {e}");
            let _ = app.emit("kernel-error", e);
            let _ = app.emit("kernel-state", "lost");
        }
    });
    Ok(())
}

#[tauri::command]
fn kernel_send(state: State<'_, Shared>, request: Request<'_>) -> Result<(), String> {
    let bytes = match request.body() {
        InvokeBody::Raw(b) => b.clone(),
        InvokeBody::Json(_) => return Err("expected a raw frame".into()),
    };
    let mut k = state.lock().unwrap();
    let stdin = k.stdin.as_mut().ok_or("the kernel is not running")?;
    stdin.write_all(&(bytes.len() as u32).to_le_bytes()).map_err(|e| e.to_string())?;
    stdin.write_all(&bytes).map_err(|e| e.to_string())?;
    stdin.flush().map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
fn kernel_restart(app: AppHandle, state: State<'_, Shared>) -> Result<(), String> {
    let shared = state.inner().clone();
    {
        let mut k = shared.lock().unwrap();
        if let Some(mut c) = k.child.take() {
            let _ = c.kill();
            let _ = c.wait();
        }
        k.stdin = None;
    }
    let _ = app.emit("kernel-state", "connecting");
    spawn_kernel(&app, &shared)
}

/// WebKitGTK turns a touchpad pinch into page zoom, which would scale the whole interface.
/// A zoom gesture on the web view's parent, in GTK's capture phase, sees the pinch first,
/// claims it (so WebKit never zooms) and forwards it to the page, which zooms the board.
#[cfg(target_os = "linux")]
fn route_pinch_to_board(app: &tauri::App) {
    use gtk::prelude::*;
    let Some(win) = app.get_webview_window("main") else { return };
    let handle = app.handle().clone();
    let _ = win.with_webview(move |wv| {
        let view = wv.inner();
        let Some(parent) = view.parent() else { return };
        let gesture = gtk::GestureZoom::new(&parent);
        gesture.set_propagation_phase(gtk::PropagationPhase::Capture);
        let h = handle.clone();
        gesture.connect_begin(move |g, _| {
            g.set_state(gtk::EventSequenceState::Claimed);
            let (x, y) = g.bounding_box_center().unwrap_or((0.0, 0.0));
            let _ = h.emit("pinch", serde_json::json!({ "phase": "begin", "scale": 1.0, "x": x, "y": y }));
        });
        let h = handle.clone();
        gesture.connect_scale_changed(move |g, scale| {
            let (x, y) = g.bounding_box_center().unwrap_or((0.0, 0.0));
            let _ = h.emit("pinch", serde_json::json!({ "phase": "update", "scale": scale, "x": x, "y": y }));
        });
        let h = handle.clone();
        gesture.connect_end(move |_, _| {
            let _ = h.emit("pinch", serde_json::json!({ "phase": "end" }));
        });
        // GTK 3 does not keep event controllers alive by itself; this one lives as long as the window
        std::mem::forget(gesture);
    });
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let shared: Shared = Arc::new(Mutex::new(Kernel::default()));
    let cwd = std::env::current_dir().unwrap_or_default();
    let first_files = files_from_args(std::env::args().skip(1), &cwd);
    let app = tauri::Builder::default()
        // a second launch (double-clicking a board, `spreadtables file.stb`) hands its files
        // to the window already open, as new tabs, and exits
        .plugin(tauri_plugin_single_instance::init(|app, argv, cwd| {
            let files = files_from_args(argv.into_iter().skip(1), Path::new(&cwd));
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.show();
                let _ = w.set_focus();
            }
            if !files.is_empty() {
                let _ = app.emit("open-files", files);
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .manage(shared.clone())
        .manage(StartupFiles(Mutex::new(first_files)))
        .invoke_handler(tauri::generate_handler![kernel_start, kernel_send, kernel_restart, startup_files])
        .setup(|_app| {
            #[cfg(target_os = "linux")]
            route_pinch_to_board(_app);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building SpreadTables");
    app.run(move |_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut c) = shared.lock().unwrap().child.take() {
                let _ = c.kill();
            }
        }
    });
}
