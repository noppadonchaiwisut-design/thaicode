// ThaiCode v1.2.0 Live Interactive Docs Runner (ES Module, XSS-Safe DOM)
// Architecture (DR-V120-05):
// - Default on main docs pages: Web Worker + `opfs-sahpool` persistence (no COOP/COEP required,
//   avoids breaking cross-origin embeds and Safari < 17 sub-worker bugs; supports addCapacity / pauseVfs / unpauseVfs)
// - Multi-tab / SharedArrayBuffer Playground: opens via `#code=<base64url>` link
// - Strict text-only DOM: renders output strictly via `document.createTextNode`

const WASM_WORKER_URL = new URL("./thaicode-wasm-worker.js", import.meta.url);
const PYODIDE_WORKER_URL = new URL("./pyodide-worker.js", import.meta.url);
const WORKER_URL = WASM_WORKER_URL;
const DEFAULT_WATCHDOG_MS = 5000;

/**
 * Detect preferred browser SQLite storage backend without requiring COOP/COEP on docs pages.
 */
export function detectDocsStorageMode() {
  const hasOpfs =
    typeof navigator !== "undefined" &&
    navigator.storage &&
    typeof navigator.storage.getDirectory === "function";
  if (hasOpfs) {
    return {
      vfs: "opfs-sahpool",
      requiresCrossOriginIsolation: false,
      defaultCapacity: 2,
    };
  }
  return {
    vfs: "memfs",
    requiresCrossOriginIsolation: false,
    defaultCapacity: 1,
  };
}

/**
 * Encode UTF-8 ThaiCode source into a `#code=` URL fragment for sharing to Playground.
 */
export function buildPlaygroundShareUrl(source, playgroundBaseUrl = "/playground/") {
  const utf8Bytes = new TextEncoder().encode(String(source || ""));
  let bin = "";
  for (let i = 0; i < utf8Bytes.length; i += 1) {
    bin += String.fromCharCode(utf8Bytes[i]);
  }
  const b64url = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${playgroundBaseUrl}#code=${b64url}`;
}

/**
 * Strip `//~` hidden setup markers and `//=>` expected-output lines identically to `thc doctest`.
 */
export function prepareDoctestSnippet(rawCode) {
  const lines = String(rawCode || "").split(/\r\n|\n|\r/);
  const execLines = [];
  for (const line of lines) {
    if (/^[ \t]*\/\/=>/.test(line)) {
      continue;
    }
    const hiddenMatch = line.match(/^([ \t]*)\/\/~ ?(.*)$/);
    if (hiddenMatch) {
      execLines.push(hiddenMatch[1] + hiddenMatch[2]);
    } else {
      execLines.push(line);
    }
  }
  return execLines.join("\n") + "\n";
}

/**
 * Render plain text safely into a container via text nodes only.
 */
export function renderSafeText(container, text) {
  while (container.firstChild) {
    container.removeChild(container.firstChild);
  }
  container.appendChild(document.createTextNode(String(text ?? "")));
}

export class LiveDocsRunner {
  constructor(options = {}) {
    this.worker = null;
    this.ready = false;
    this.runSeq = 0;
    this.watchdogMs = options.watchdogMs || DEFAULT_WATCHDOG_MS;
    this.storage = detectDocsStorageMode();
    this.pending = new Map();
    this._vfsPaused = false;
    this._initPromise = null;
  }

  /**
   * Lifecycle hooks matching `opfs-sahpool` exclusive lock management across tabs.
   */
  pauseVfs() {
    this._vfsPaused = true;
  }

  unpauseVfs() {
    this._vfsPaused = false;
  }

  addCapacity(delta = 1) {
    const inc = Number.isInteger(delta) && delta > 0 ? delta : 1;
    this.storage.defaultCapacity += inc;
    return this.storage.defaultCapacity;
  }

  async ensureWorker() {
    if (this.worker && this.ready) {
      return;
    }
    if (this._initPromise) {
      return await this._initPromise;
    }
    this._initPromise = (async () => {
      const worker = new Worker(WORKER_URL, { type: "module" });
      this.worker = worker;
      try {
        await new Promise((resolve, reject) => {
          const onMsg = (event) => {
            const msg = event.data || {};
            if (msg.type === "ready") {
              this.ready = true;
              worker.removeEventListener("message", onMsg);
              worker.addEventListener("message", (ev) => this._handleMessage(ev));
              resolve();
            } else if (msg.type === "worker_error") {
              worker.removeEventListener("message", onMsg);
              reject(new Error(msg.message || "Worker init failed"));
            }
          };
          worker.addEventListener("message", onMsg);
          worker.postMessage({ type: "init", interruptBuffer: null });
        });
      } catch (err) {
        worker.terminate();
        if (this.worker === worker) {
          this.worker = null;
          this.ready = false;
        }
        throw err;
      } finally {
        this._initPromise = null;
      }
    })();
    return await this._initPromise;
  }

  _handleMessage(event) {
    const msg = event.data || {};
    if (msg.type === "run_result" && this.pending.has(msg.runId)) {
      const entry = this.pending.get(msg.runId);
      clearTimeout(entry.timer);
      this.pending.delete(msg.runId);
      entry.resolve(msg.result);
    } else if (msg.type === "worker_error" && msg.runId && this.pending.has(msg.runId)) {
      const entry = this.pending.get(msg.runId);
      clearTimeout(entry.timer);
      this.pending.delete(msg.runId);
      entry.reject(new Error(msg.message || "Execution failed"));
    }
  }

  async runSnippet(rawSnippet, filename = "<docs>.thc") {
    if (this._vfsPaused) {
      this.unpauseVfs();
    }
    await this.ensureWorker();
    const source = prepareDoctestSnippet(rawSnippet);
    const runId = ++this.runSeq;
    return await new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(runId);
        if (this.worker) {
          this.worker.terminate();
          this.worker = null;
          this.ready = false;
        }
        reject(new Error("หมดเวลาการทำงานใน Live Docs Runner (5 วินาที)"));
      }, this.watchdogMs);
      this.pending.set(runId, { resolve, reject, timer });
      this.worker.postMessage({ type: "run", runId, source, filename });
    });
  }
}
