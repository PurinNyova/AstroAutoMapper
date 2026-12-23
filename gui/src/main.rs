//! Desktop shell around `generate.py` and `scripts/gui_bridge.py`: runs them through uv, streams their output to the
//! UI, lists finished charts.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::collections::BTreeMap;
use std::io::{BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::{env, fs, thread};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::{AppHandle, Emitter, Manager, RunEvent, State};

struct Core {
    root: PathBuf,
    job: Mutex<Option<Child>>,
}

#[derive(Serialize)]
struct Model {
    path: String,
    name: String,
    inpaint: bool,
}

/// An entry of src/astromapper/models.json. Python does the downloading and checks the hash.
#[derive(Serialize, Deserialize)]
struct Download {
    name: String,
    about: String,
    path: String,
    bytes: u64,
    inpaint: bool,
}

#[derive(Deserialize)]
struct Catalog {
    models: Vec<Download>,
}

#[derive(Serialize)]
struct Status {
    project: bool,
    uv: bool,
    models: Vec<Model>,
    downloads: Vec<Download>,
    charters: Vec<String>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Options {
    audio: String,
    title: String,
    artist: String,
    slot: String,
    level: String,
    bpm: Option<f64>,
    first: Option<f64>,
    touch: bool,
    charter: String,
    checkpoint: String,
    seed: u32,
    temperature: f64,
    max_repeat: u32,
}

/// The project folder is the closest parent of the executable that holds generate.py.
#[cfg(not(feature = "portable"))]
fn find_root() -> PathBuf {
    let exe = env::current_exe().unwrap_or_default();
    exe.ancestors()
        .find(|p| p.join("generate.py").is_file())
        .map(Path::to_path_buf)
        .unwrap_or_else(|| env::current_dir().unwrap_or_default())
}

#[cfg(feature = "portable")]
fn install_runtime() -> std::io::Result<PathBuf> {
    let local = env::var_os("LOCALAPPDATA").ok_or_else(|| std::io::Error::other("Missing LOCALAPPDATA"))?;
    let root = PathBuf::from(local).join("AstroMapper");
    let files: &[(&str, &[u8])] = include!(env!("ASTROMAPPER_RUNTIME"));
    for &(name, bytes) in files {
        let path = root.join(name);
        if fs::read(&path).as_deref().ok() != Some(bytes) {
            fs::create_dir_all(path.parent().unwrap())?;
            fs::write(path, bytes)?;
        }
    }
    Ok(root)
}

fn hidden(program: &str) -> Command {
    let mut c = Command::new(program);
    c.stdin(Stdio::null());
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut c, 0x0800_0000); // CREATE_NO_WINDOW
    #[cfg(unix)]
    std::os::unix::process::CommandExt::process_group(&mut c, 0); // lets stop_job kill the children too
    c
}

fn uv(root: &Path) -> Command {
    let mut c = hidden("uv");
    // UV_NO_DEV: training and test packages are not needed here
    c.current_dir(root).envs([("PYTHONUNBUFFERED", "1"), ("PYTHONUTF8", "1"), ("UV_NO_DEV", "1")]);
    c
}

fn python(root: &Path) -> Command {
    let mut c = uv(root);
    c.args(["run", "python"]);
    c
}

fn bridge_command(root: &Path, command: &str) -> Command {
    let mut c = python(root);
    c.args(["scripts/gui_bridge.py", command]).stdin(Stdio::piped());
    c
}

/// Python reads all of stdin before it answers. If it died early, its own error message says why.
fn send(child: &mut Child, request: &Value) {
    if let Some(mut pipe) = child.stdin.take() {
        let _ = pipe.write_all(request.to_string().as_bytes());
    }
}

fn uv_error(e: std::io::Error) -> String {
    format!("Could not start uv: {e}")
}

/// Emits a "log" event per line and returns the last one. Progress bars redraw with \r, so that ends a line too.
/// JSON results are not logged.
fn stream(app: &AppHandle, pipe: impl Read) -> String {
    let (mut line, mut last) = (Vec::new(), String::new());
    let mut flush = |line: &mut Vec<u8>| {
        if !line.is_empty() {
            last = String::from_utf8_lossy(line).into_owned();
            if !last.starts_with('{') {
                let _ = app.emit("log", &last);
            }
            line.clear();
        }
    };
    for b in BufReader::new(pipe).bytes().map_while(Result::ok) {
        if b == b'\n' || b == b'\r' {
            flush(&mut line);
        } else {
            line.push(b);
        }
    }
    flush(&mut line);
    last
}

/// Runs a cancellable job and returns its last stdout line.
fn run_job(app: &AppHandle, core: &Core, mut cmd: Command, request: &Value) -> Result<String, String> {
    let (out, err) = {
        let mut job = core.job.lock().unwrap();
        if job.is_some() {
            return Err("Something is already running.".into());
        }
        let mut child = cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(uv_error)?;
        send(&mut child, request);
        let pipes = (child.stdout.take().unwrap(), child.stderr.take().unwrap());
        *job = Some(child);
        pipes
    };
    let result = thread::scope(|s| {
        s.spawn(|| stream(app, err));
        stream(app, out)
    });
    // stop_job() takes the child, so an empty slot means the user cancelled.
    let mut child = core.job.lock().unwrap().take().ok_or("cancelled")?;
    match child.wait() {
        Ok(s) if s.success() => Ok(result),
        _ => Err("failed".into()),
    }
}

/// Kills the whole process tree: Python outlives uv if only uv is killed.
fn stop_job(core: &Core) {
    if let Some(mut child) = core.job.lock().unwrap().take() {
        #[cfg(windows)]
        let _ = hidden("taskkill").args(["/T", "/F", "/PID", &child.id().to_string()]).output();
        #[cfg(unix)]
        let _ = hidden("kill").args(["-9", "--", &format!("-{}", child.id())]).output();
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// "Title [13+]", safe as a file name and not taken yet.
fn new_folder(out: &Path, title: &str, level: &str) -> String {
    let clean: String = title
        .chars()
        .map(|c| if c.is_control() || r#"<>:"/\|?*"#.contains(c) { '_' } else { c })
        .take(80)
        .collect();
    let base = format!("{} [{level}]", clean.trim().trim_start_matches('.'));
    let mut name = base.clone();
    let mut n = 2;
    while out.join(&name).exists() {
        name = format!("{base} {n}");
        n += 1;
    }
    name
}

fn list(dir: PathBuf) -> Vec<String> {
    let files = fs::read_dir(dir).into_iter().flatten().flatten();
    let mut names: Vec<String> = files.map(|f| f.file_name().to_string_lossy().into_owned()).collect();
    names.sort();
    names
}

/// Run folders whose training config says `inpaint: true`. Python checks the checkpoint itself again when loading.
fn inpaint_runs(root: &Path) -> Vec<String> {
    let configs = root.join("configs");
    list(configs.clone())
        .iter()
        .filter_map(|f| fs::read_to_string(configs.join(f)).ok())
        .filter(|t| t.lines().any(|l| l.trim() == "inpaint: true"))
        .filter_map(|t| t.lines().find_map(|l| Some(l.strip_prefix("out:")?.trim().to_string())))
        .collect()
}

/// Models installed here: first those the app can download, then any other checkpoint found.
fn models(root: &Path, catalog: &[Download]) -> Vec<Model> {
    let mut found: Vec<Model> =
        catalog.iter().map(|d| Model { path: d.path.clone(), name: d.name.clone(), inpaint: d.inpaint }).collect();
    let inpaint = inpaint_runs(root);
    let mut other = |path: String, name: String| {
        if !found.iter().any(|m| m.path == path) {
            found.push(Model { inpaint: inpaint.iter().any(|r| path.starts_with(&format!("{r}/"))), path, name });
        }
    };
    for f in list(root.join("checkpoints")) {
        if f.ends_with(".pt") {
            other(format!("checkpoints/{f}"), f.trim_end_matches(".pt").into());
        }
    }
    for d in list(root.join("runs")) {
        other(format!("runs/{d}/best.pt"), format!("{d} · best"));
    }
    found.retain(|m| root.join(&m.path).is_file());
    found
}

#[tauri::command(async)]
fn status(core: State<Core>) -> Status {
    let root = &core.root;
    let charters = fs::read_to_string(root.join("src/astromapper/charters.json")).unwrap_or_default();
    let catalog = fs::read_to_string(root.join("src/astromapper/models.json")).unwrap_or_default();
    let downloads = serde_json::from_str::<Catalog>(&catalog).map(|c| c.models).unwrap_or_default();
    Status {
        project: root.join("generate.py").is_file(),
        uv: uv(root).arg("--version").output().is_ok(),
        models: models(root, &downloads),
        downloads,
        charters: serde_json::from_str(&charters).unwrap_or_default(),
    }
}

#[tauri::command(async)]
fn generate(app: AppHandle, core: State<Core>, options: Options) -> Result<String, String> {
    let o = options;
    let name = new_folder(&core.root.join("out"), &o.title, &o.level);
    let mut c = python(&core.root);
    c.arg("generate.py").arg(&o.audio);
    // --key=value keeps values that start with "-" from being read as flags
    c.args([
        format!("--title={}", o.title),
        format!("--artist={}", o.artist),
        format!("--slot={}", o.slot),
        format!("--level={}", o.level),
        format!("--checkpoint={}", o.checkpoint),
        format!("--seed={}", o.seed),
        format!("--temperature={}", o.temperature),
        format!("--max-repeat={}", o.max_repeat),
        format!("--out=out/{name}"),
    ]);
    if let Some(v) = o.bpm {
        c.arg(format!("--bpm={v}"));
    }
    if let Some(v) = o.first {
        c.arg(format!("--first={v}"));
    }
    if !o.touch {
        c.arg("--no-touch");
    }
    if !o.charter.is_empty() {
        c.arg(format!("--charter={}", o.charter));
    }
    run_job(&app, &core, c, &Value::Null)?;
    Ok(name)
}

#[tauri::command(async)]
fn cancel(core: State<Core>) {
    stop_job(&core);
}

/// Finished charts, newest first: the maidata header fields plus "folder".
#[tauri::command(async)]
fn library(core: State<Core>) -> Vec<BTreeMap<String, String>> {
    let mut found = Vec::new();
    for d in fs::read_dir(core.root.join("out")).into_iter().flatten().flatten() {
        let file = d.path().join("maidata.txt");
        let Ok(text) = fs::read_to_string(&file) else { continue };
        let mut fields: BTreeMap<String, String> = text
            .lines()
            .filter_map(|l| l.strip_prefix('&')?.split_once('='))
            .filter(|(k, _)| !k.starts_with("inote"))
            .map(|(k, v)| (k.into(), v.into()))
            .collect();
        fields.insert("folder".into(), d.file_name().to_string_lossy().into());
        if d.path().join("editor.json").is_file() {
            fields.insert("project".into(), "yes".into());
        }
        found.push((fs::metadata(&file).and_then(|m| m.modified()).ok(), fields));
    }
    found.sort_by_key(|f| std::cmp::Reverse(f.0));
    found.into_iter().map(|f| f.1).collect()
}

/// Quick calls. Long ones go through `bridge_job`, which reports progress and can be cancelled.
#[tauri::command(async)]
fn bridge(core: State<Core>, command: String, request: Value) -> Result<String, String> {
    let mut cmd = bridge_command(&core.root, &command);
    let mut child = cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(uv_error)?;
    send(&mut child, &request);
    let r = child.wait_with_output().map_err(|e| e.to_string())?;
    let (out, err) = (String::from_utf8_lossy(&r.stdout), String::from_utf8_lossy(&r.stderr));
    let text = if r.status.success() { &out } else { &err };
    let last = text.trim().lines().last().unwrap_or("Unknown error").to_string();
    if r.status.success() { Ok(last) } else { Err(last) }
}

#[tauri::command(async)]
fn bridge_job(app: AppHandle, core: State<Core>, command: String, request: Value) -> Result<String, String> {
    run_job(&app, &core, bridge_command(&core.root, &command), &request)
}

#[tauri::command(async)]
fn reveal(core: State<Core>, folder: String) -> Result<(), String> {
    tauri_plugin_opener::reveal_item_in_dir(core.root.join("out").join(folder).join("maidata.txt")).map_err(|e| e.to_string())
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            #[cfg(feature = "portable")]
            let root = install_runtime()?;
            #[cfg(not(feature = "portable"))]
            let root = find_root();
            if root.join("generate.py").is_file() {
                fs::create_dir_all(root.join("out"))?;
                app.asset_protocol_scope().allow_directory(root.join("out"), true)?;
            }
            app.manage(Core { root, job: Mutex::new(None) });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            status, generate, cancel, library, bridge, bridge_job, reveal
        ])
        .build(tauri::generate_context!())
        .expect("failed to start AstroMapper")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop_job(&app.state::<Core>());
            }
        });
}

#[test]
fn folder_names_are_safe_and_unique() {
    let out = env::temp_dir().join(format!("astromapper-test-{}", std::process::id()));
    assert_eq!(new_folder(&out, r"..\a/b: c?", "13+"), "_a_b_ c_ [13+]");
    fs::create_dir_all(out.join("曲 [12]")).unwrap();
    assert_eq!(new_folder(&out, "曲", "12"), "曲 [12] 2");
    fs::remove_dir_all(out).unwrap();
}
