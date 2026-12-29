// ThaiCode v0.6.0 Dedicated ES Module Web Worker (Pyodide 314.0.8 / Python 3.14.2)
// Never uses importScripts() — loads pyodide.mjs natively as an ES module.

import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

const PYODIDE_INDEX_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
const BUNDLE_URL = new URL("./dist/thaicode.zip", import.meta.url).href;
const WORKSPACE_DIR = "/workspace";

let pyodideInstance = null;
let interruptView = null;
let sqliteLoaded = false;

async function initRuntime(interruptBuffer) {
  if (pyodideInstance) {
    self.postMessage({
      type: "ready",
      pythonVersion: pyodideInstance.runPython("import sys; sys.version.split()[0]"),
      softInterrupt: Boolean(interruptView),
    });
    return;
  }

  self.postMessage({
    type: "status",
    phase: "loading_pyodide",
    message: "กำลังดาวน์โหลด Pyodide 314.0.8 (WebAssembly)...",
  });

  pyodideInstance = await loadPyodide({
    indexURL: PYODIDE_INDEX_URL,
    // Keep Pyodide boot messages out of ThaiCode stdout
    stdout: () => {},
    stderr: () => {},
  });

  if (interruptBuffer && typeof SharedArrayBuffer === "function" && interruptBuffer instanceof SharedArrayBuffer) {
    interruptView = new Int32Array(interruptBuffer);
    pyodideInstance.setInterruptBuffer(interruptView);
  }

  self.postMessage({
    type: "status",
    phase: "loading_bundle",
    message: "กำลังติดตั้งตัวแปลภาษาไทยโค้ด (thaicode.zip)...",
  });

  const resp = await fetch(BUNDLE_URL, { cache: "no-cache" });
  if (!resp.ok) {
    throw new Error(`ไม่สามารถดาวน์โหลด thaicode.zip ได้ (HTTP ${resp.status})`);
  }
  const zipBytes = new Uint8Array(await resp.arrayBuffer());
  pyodideInstance.FS.writeFile("/home/pyodide/thaicode.zip", zipBytes);

  const pythonVersion = await pyodideInstance.runPythonAsync(`
import os, sys, zipfile

with zipfile.ZipFile("/home/pyodide/thaicode.zip", "r") as zf:
    zf.extractall("/home/pyodide")

if "/home/pyodide" not in sys.path:
    sys.path.insert(0, "/home/pyodide")

os.makedirs("${WORKSPACE_DIR}", exist_ok=True)

import thaicode
import thaicode.web_bridge
sys.version.split()[0]
`);

  self.postMessage({
    type: "ready",
    pythonVersion: String(pythonVersion),
    softInterrupt: Boolean(interruptView),
  });
}

async function handleRun(runId, source, filename) {
  if (!pyodideInstance) {
    throw new Error("ตัวแปลภาษาไทยโค้ดยังไม่พร้อมใช้งาน");
  }

  // Clear any prior interrupt signal before starting a new execution
  if (interruptView) {
    Atomics.store(interruptView, 0, 0);
  }

  // Lazy-load Pyodide sqlite3 ONLY when the user script imports มาตรฐาน/ฐานข้อมูล
  if (!sqliteLoaded && typeof source === "string" && source.includes("มาตรฐาน/ฐานข้อมูล")) {
    self.postMessage({
      type: "status",
      phase: "loading_sqlite",
      message: "กำลังโหลดแพ็กเกจ sqlite3 (โหมดเซสชันชั่วคราว)...",
    });
    await pyodideInstance.loadPackage("sqlite3");
    sqliteLoaded = true;
  }

  // Pass source strictly via Worker global properties (never template interpolation)
  self.thc_source = typeof source === "string" ? source : "";
  self.thc_filename = typeof filename === "string" && filename ? filename : "<playground>.thc";

  try {
    const rawJson = await pyodideInstance.runPythonAsync(`
from js import thc_source, thc_filename
from thaicode.web_bridge import run_web_source

run_web_source(
    str(thc_source),
    filename=str(thc_filename),
    workspace_dir="${WORKSPACE_DIR}",
)
`);
    const result = JSON.parse(String(rawJson));
    self.postMessage({
      type: "run_result",
      runId,
      result,
    });
  } finally {
    delete self.thc_source;
    delete self.thc_filename;
    if (interruptView) {
      Atomics.store(interruptView, 0, 0);
    }
  }
}

async function handleListFiles(requestId) {
  if (!pyodideInstance) {
    return;
  }
  const rawJson = await pyodideInstance.runPythonAsync(`
from thaicode.web_bridge import list_workspace_files_json
list_workspace_files_json("${WORKSPACE_DIR}")
`);
  self.postMessage({
    type: "workspace_list",
    requestId,
    payload: JSON.parse(String(rawJson)),
  });
}

async function handleReadFile(requestId, relPath) {
  if (!pyodideInstance) {
    return;
  }
  self.thc_rel_path = typeof relPath === "string" ? relPath : "";
  try {
    const rawJson = await pyodideInstance.runPythonAsync(`
from js import thc_rel_path
from thaicode.web_bridge import read_workspace_file_json
read_workspace_file_json(str(thc_rel_path), workspace_dir="${WORKSPACE_DIR}")
`);
    self.postMessage({
      type: "workspace_file",
      requestId,
      payload: JSON.parse(String(rawJson)),
    });
  } finally {
    delete self.thc_rel_path;
  }
}

async function handleFormat(requestId, source, maxWidth, filename) {
  if (!pyodideInstance) {
    throw new Error("ตัวแปลภาษาไทยโค้ดยังไม่พร้อมใช้งาน");
  }
  self.thc_source = typeof source === "string" ? source : "";
  self.thc_filename = typeof filename === "string" && filename ? filename : "<playground>.thc";
  self.thc_max_width = Number.isInteger(maxWidth) && maxWidth > 0 ? maxWidth : 80;
  try {
    const rawJson = await pyodideInstance.runPythonAsync(`
from js import thc_source, thc_filename, thc_max_width
from thaicode.web_bridge import format_web_source_json
format_web_source_json(str(thc_source), max_width=int(thc_max_width), filename=str(thc_filename))
`);
    self.postMessage({
      type: "format_result",
      requestId,
      result: JSON.parse(String(rawJson)),
    });
  } finally {
    delete self.thc_source;
    delete self.thc_filename;
    delete self.thc_max_width;
  }
}

async function handleTest(runId, source, filename) {
  if (!pyodideInstance) {
    throw new Error("ตัวแปลภาษาไทยโค้ดยังไม่พร้อมใช้งาน");
  }
  if (interruptView) {
    Atomics.store(interruptView, 0, 0);
  }
  if (!sqliteLoaded && typeof source === "string" && source.includes("มาตรฐาน/ฐานข้อมูล")) {
    self.postMessage({
      type: "status",
      phase: "loading_sqlite",
      message: "กำลังโหลดแพ็กเกจ sqlite3 (โหมดเซสชันชั่วคราว)...",
    });
    await pyodideInstance.loadPackage("sqlite3");
    sqliteLoaded = true;
  }
  self.thc_source = typeof source === "string" ? source : "";
  self.thc_filename = typeof filename === "string" && filename ? filename : "playground_test.thc";
  try {
    const rawJson = await pyodideInstance.runPythonAsync(`
from js import thc_source, thc_filename
from thaicode.web_bridge import run_web_tests_json
run_web_tests_json(str(thc_source), filename=str(thc_filename), workspace_dir="${WORKSPACE_DIR}")
`);
    self.postMessage({
      type: "test_result",
      runId,
      result: JSON.parse(String(rawJson)),
    });
  } finally {
    delete self.thc_source;
    delete self.thc_filename;
    if (interruptView) {
      Atomics.store(interruptView, 0, 0);
    }
  }
}

async function handleClearWorkspace(requestId) {
  if (!pyodideInstance) {
    return;
  }
  const rawJson = await pyodideInstance.runPythonAsync(`
from thaicode.web_bridge import clear_workspace_json
clear_workspace_json("${WORKSPACE_DIR}")
`);
  self.postMessage({
    type: "workspace_cleared",
    requestId,
    payload: JSON.parse(String(rawJson)),
  });
}

self.onmessage = async (event) => {
  const msg = event.data || {};
  try {
    switch (msg.type) {
      case "init":
        await initRuntime(msg.interruptBuffer || null);
        break;
      case "run":
        await handleRun(msg.runId, msg.source, msg.filename);
        break;
      case "fmt":
        await handleFormat(msg.requestId, msg.source, msg.maxWidth, msg.filename);
        break;
      case "test":
        await handleTest(msg.runId, msg.source, msg.filename);
        break;
      case "list_files":
        await handleListFiles(msg.requestId);
        break;
      case "read_file":
        await handleReadFile(msg.requestId, msg.path);
        break;
      case "clear_workspace":
        await handleClearWorkspace(msg.requestId);
        break;
      default:
        break;
    }
  } catch (err) {
    const errorMessage = err instanceof Error ? err.message : String(err);
    self.postMessage({
      type: "worker_error",
      runId: msg.runId ?? null,
      requestId: msg.requestId ?? null,
      message: errorMessage,
    });
  }
};
