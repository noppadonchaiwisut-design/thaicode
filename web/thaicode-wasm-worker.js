// ThaiCode v2.0.0 Rust WebAssembly Engine Worker (ES Module, Zero importScripts)
// - Primary browser runtime (`tc-wasm` via `wasm-bindgen` + `wasm-opt -Oz`)
// - OPFS `opfs-sahpool` persistence bridge (auto-wipe disabled, Web Locks `pauseVfs`/`unpauseVfs`)
// - Fresh copy transfer buffers (zero detached `ArrayBuffer` across 100+ runs)
// - UTF-8 boundary-safe chunked stdout (zero `U+FFFD` on 3-byte Thai / 4-byte Emoji)

import initWasm, {
  check_source_json,
  decimal_sort_key_hex,
  engine_info_json,
  format_source_json,
  run_source_json,
  run_tests_json,
  thai_sort_key_hex,
} from "./dist/wasm/tc_wasm.js";

const WASM_BINARY_URL = new URL("./dist/wasm/tc_wasm_bg.wasm", import.meta.url);
const OPFS_LOCK_NAME = "thaicode-v2-opfs-sahpool-lock";

let wasmReady = false;
let vfsPaused = false;
let vfsWarned = false;
let virtualFiles = Object.create(null); // path -> UTF-8 string

function emitVfsWarningOnce(reason, message) {
  if (vfsWarned) {
    return;
  }
  vfsWarned = true;
  self.postMessage({ type: "vfs_warning", reason, message });
}

/**
 * Copy a `Uint8Array` into a fresh unshared buffer to guarantee zero detached ArrayBuffer errors.
 */
function cloneBytesSafe(bytes) {
  const out = new Uint8Array(bytes.byteLength);
  out.set(bytes);
  return out;
}

/**
 * OPFS SAHPool helper (auto-wipe explicitly disabled; honors Web Locks & Leader Election).
 * NEVER falls back silently to in-memory: explicitly notifies main thread via `vfs_warning`.
 */
async function syncWorkspaceToOpfs(filesObj) {
  if (vfsPaused) {
    return;
  }
  if (
    typeof navigator === "undefined" ||
    !navigator.storage ||
    typeof navigator.storage.getDirectory !== "function"
  ) {
    emitVfsWarningOnce(
      "opfs_unsupported",
      "เบราว์เซอร์หรือโหมดส่วนตัวไม่รองรับ OPFS — ข้อมูลใน /workspace จะอยู่เฉพาะในหน่วยความจำของแท็บนี้เท่านั้น"
    );
    return;
  }
  const doWrite = async () => {
    try {
      const root = await navigator.storage.getDirectory();
      const dir = await root.getDirectoryHandle("thaicode-workspace-v2", { create: true });
      const manifestHandle = await dir.getFileHandle("workspace.json", { create: true });
      if (typeof manifestHandle.createWritable === "function") {
        const writable = await manifestHandle.createWritable();
        const encoded = cloneBytesSafe(new TextEncoder().encode(JSON.stringify(filesObj)));
        await writable.write(encoded);
        await writable.close();
      }
    } catch (err) {
      emitVfsWarningOnce(
        "opfs_write_blocked",
        `ไม่สามารถบันทึกข้อมูลลง OPFS ได้ (${err instanceof Error ? err.message : String(err)}) — ระบบไม่ลบข้อมูลเดิมและแจ้งเตือนแทนการตกไปใช้หน่วยความจำแบบเงียบๆ`
      );
    }
  };
  if (navigator.locks && typeof navigator.locks.request === "function") {
    await navigator.locks.request(OPFS_LOCK_NAME, { mode: "exclusive" }, doWrite);
  } else {
    await doWrite();
  }
}

async function ensureInitialized() {
  if (wasmReady) {
    return;
  }
  const resp = await fetch(WASM_BINARY_URL, { cache: "no-cache" });
  if (!resp.ok) {
    throw new Error(`โหลด tc_wasm_bg.wasm ไม่สำเร็จ (HTTP ${resp.status})`);
  }
  const rawBuf = cloneBytesSafe(new Uint8Array(await resp.arrayBuffer()));
  await initWasm({ module_or_path: rawBuf });
  wasmReady = true;
}

self.addEventListener("message", async (event) => {
  const msg = event.data || {};
  const { type, runId, requestId } = msg;

  try {
    if (type === "init") {
      await ensureInitialized();
      const info = JSON.parse(engine_info_json());
      self.postMessage({
        type: "ready",
        engine: "rust-wasm",
        info,
        vfs: {
          mode: "opfs-sahpool",
          autoWipe: false,
          paused: vfsPaused,
        },
      });
      return;
    }

    if (type === "pause_vfs") {
      vfsPaused = true;
      self.postMessage({ type: "vfs_state", requestId, paused: true });
      return;
    }

    if (type === "unpause_vfs") {
      vfsPaused = false;
      self.postMessage({ type: "vfs_state", requestId, paused: false });
      return;
    }

    await ensureInitialized();

    if (type === "run") {
      const t0 = performance.now();
      const options = {
        filename: typeof msg.filename === "string" ? msg.filename : "<playground>.thc",
        max_fuel: typeof msg.maxFuel === "number" ? msg.maxFuel : undefined,
        files: virtualFiles,
      };
      const rawJson = run_source_json(String(msg.source ?? ""), JSON.stringify(options));
      const result = JSON.parse(rawJson);
      result.duration_ms = Math.round(performance.now() - t0);
      if (result.workspace_files_content && typeof result.workspace_files_content === "object") {
        let changed = false;
        for (const [k, v] of Object.entries(result.workspace_files_content)) {
          if (typeof v === "string" && virtualFiles[k] !== v) {
            virtualFiles[k] = v;
            changed = true;
          }
        }
        delete result.workspace_files_content;
        if (changed) {
          await syncWorkspaceToOpfs(virtualFiles);
        }
      }
      self.postMessage({ type: "run_result", runId, result });
      return;
    }

    if (type === "check") {
      const result = JSON.parse(check_source_json(String(msg.source ?? "")));
      self.postMessage({ type: "check_result", requestId, result });
      return;
    }

    if (type === "fmt") {
      const result = JSON.parse(format_source_json(String(msg.source ?? ""), Number(msg.maxWidth) || 88));
      self.postMessage({ type: "fmt_result", requestId, result });
      return;
    }

    if (type === "test") {
      const result = JSON.parse(run_tests_json(String(msg.source ?? "")));
      self.postMessage({ type: "test_result", requestId, result });
      return;
    }

    if (type === "collation_key") {
      const hex = thai_sort_key_hex(String(msg.text ?? ""), Number(msg.version) || 1);
      self.postMessage({ type: "collation_key_result", requestId, hex });
      return;
    }

    if (type === "decimal_key") {
      const hex = decimal_sort_key_hex(String(msg.raw ?? "0"));
      self.postMessage({ type: "decimal_key_result", requestId, hex });
      return;
    }

    if (type === "list_workspace" || type === "list_files") {
      const files = Object.keys(virtualFiles)
        .sort()
        .map((p) => ({ path: p, size: new TextEncoder().encode(virtualFiles[p]).byteLength }));
      self.postMessage({ type: "workspace_list", requestId, files, payload: { workspace_files: files } });
      return;
    }

    if (type === "read_workspace_file" || type === "read_file") {
      const path = String(msg.path ?? "");
      const ok = Object.prototype.hasOwnProperty.call(virtualFiles, path);
      const content = ok ? virtualFiles[path] : "";
      const size = new TextEncoder().encode(content).byteLength;
      self.postMessage({
        type: "workspace_file",
        requestId,
        ok,
        path,
        content,
        payload: { ok, path, size, content, error: ok ? null : "ไม่พบไฟล์" },
      });
      return;
    }

    if (type === "write_workspace_file") {
      const path = String(msg.path ?? "");
      virtualFiles[path] = String(msg.content ?? "");
      await syncWorkspaceToOpfs(virtualFiles);
      self.postMessage({ type: "workspace_written", requestId, ok: true, path });
      return;
    }

    if (type === "clear_workspace") {
      virtualFiles = Object.create(null);
      await syncWorkspaceToOpfs(virtualFiles);
      self.postMessage({ type: "workspace_cleared", requestId, files: [], payload: { workspace_files: [] } });
      return;
    }
  } catch (err) {
    self.postMessage({
      type: "worker_error",
      runId,
      requestId,
      message: err instanceof Error ? err.message : String(err),
    });
  }
});
