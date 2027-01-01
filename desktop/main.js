/* NiChou 桌面客户端主进程：macOS / Windows / Linux 共用
 * 启动内嵌 Python 行情引擎（engine/server.py），再用 BrowserWindow 加载引擎自带页面。
 * 与 iOS 版共用同一套 engine/ 与 web/，口径与界面完全一致。 */
const { app, BrowserWindow, Menu, dialog, shell } = require("electron");
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");
const os = require("os");

let win = null;
let engineProc = null;
let enginePort = 8765;

function engineDir() {
  if (app.isPackaged) return path.join(process.resourcesPath, "engine");
  const local = path.join(__dirname, "engine");
  return fs.existsSync(path.join(local, "engine", "server.py"))
    ? local
    : path.join(__dirname, "..", "iOS", "engine");
}

function dataDir() {
  if (process.env.NICHOU_DATA_DIR) return process.env.NICHOU_DATA_DIR;
  if (process.platform === "win32") return path.join(process.env.APPDATA || os.homedir(), "nichou");
  if (process.platform === "linux") return path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config"), "nichou");
  return path.join(os.homedir(), "Library", "Application Support", "nichou");
}

function pythonCmd() {
  if (process.env.NICHOU_PYTHON) return process.env.NICHOU_PYTHON;
  return process.platform === "win32" ? "python" : "python3";
}

function startEngine() {
  const dir = engineDir();
  if (!fs.existsSync(path.join(dir, "engine", "server.py"))) {
    dialog.showErrorBox("引擎缺失", "未找到内嵌行情引擎：\n" + path.join(dir, "engine", "server.py"));
    return Promise.reject(new Error("engine missing"));
  }
  const env = Object.assign({}, process.env, {
    NICHOU_DATA_DIR: dataDir(),
    PYTHONUNBUFFERED: "1",
    PYTHONIOENCODING: "utf-8"
  });
  const code = "import sys; sys.path.insert(0, '.'); from engine.server import serve; serve()";
  engineProc = spawn(pythonCmd(), ["-c", code], { cwd: dir, env, stdio: ["ignore", "pipe", "pipe"] });
  let out = "";
  engineProc.stdout.on("data", (b) => {
    const s = b.toString("utf-8");
    out += s;
    const m = /listening on http:\/\/[^\s:]+:(\d+)/.exec(out);
    if (m) enginePort = Number(m[1]);
    if (process.env.NICHOU_DEBUG) console.log("[engine]", s.trim());
  });
  engineProc.stderr.on("data", (b) => {
    if (process.env.NICHOU_DEBUG) console.error("[engine:err]", b.toString("utf-8").trim());
  });
  engineProc.on("exit", (code, sig) => {
    engineProc = null;
    if (!app.isQuitting && win) {
      dialog.showMessageBox(win, {
        type: "warning",
        title: "行情引擎已退出",
        message: `本地引擎意外退出（code=${code}, sig=${sig}），可点击「重启引擎」恢复。`,
        buttons: ["重启引擎", "忽略"]
      }).then(r => { if (r.response === 0) startEngine().then(loadApp).catch(() => {}); });
    }
  });
  return new Promise((resolve, reject) => {
    const deadline = Date.now() + 60000;
    const timer = setInterval(() => {
      const http = require("http");
      const req = http.get(`http://127.0.0.1:${enginePort}/api/state`, { timeout: 1500 }, (res) => {
        res.resume();
        clearInterval(timer);
        resolve(enginePort);
      });
      req.on("error", () => {
        if (Date.now() > deadline) {
          clearInterval(timer);
          reject(new Error("引擎启动超时（60s）"));
        }
      });
      req.on("timeout", () => req.destroy());
    }, 400);
  });
}

async function loadApp() {
  await win.loadURL(`http://127.0.0.1:${enginePort}/`);
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 960,
    minHeight: 640,
    title: "大模型热力图选股系统",
    backgroundColor: "#0b0d0c",
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: false
    }
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.on("closed", () => { win = null; });

  const menu = Menu.buildFromTemplate([
    { label: "文件", submenu: [
      { label: "刷新", accelerator: "CmdOrCtrl+R", click: () => win && win.reload() },
      { type: "separator" },
      { role: "quit", label: "退出" }
    ]},
    { label: "视图", submenu: [
      { role: "reload", label: "重新加载" },
      { role: "toggleDevTools", label: "开发者工具" },
      { type: "separator" },
      { role: "resetZoom", label: "实际大小" },
      { role: "zoomIn", label: "放大" },
      { role: "zoomOut", label: "缩小" }
    ]},
    { label: "帮助", submenu: [
      { label: "关于大模型热力图选股系统", click: () => dialog.showMessageBox(win, {
        type: "info", title: "关于",
        message: "大模型热力图选股系统",
        detail: `跨平台桌面客户端 · 内嵌本地行情引擎\n数据目录：${dataDir()}\n引擎端口：${enginePort}`
      }) }
    ]}
  ]);
  Menu.setApplicationMenu(menu);

  startEngine().then(loadApp).catch((e) => {
    dialog.showErrorBox("无法启动行情引擎", String(e && e.message || e));
  });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.whenReady().then(createWindow);
}

app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
app.on("activate", () => { if (!win) createWindow(); });
app.on("before-quit", () => {
  app.isQuitting = true;
  if (engineProc) { try { engineProc.kill("SIGTERM"); } catch (_) {} }
});
