// ThaiCode v2.1.1 Main UI Thread Controller
// - Two-Tier Watchdog (5,000 ms): Soft Interrupt (400 ms) + Hard worker.terminate() & Auto-Reboot
// - XSS-safe DOM <mark> Highlighting strictly using createTextNode() (zero innerHTML usage)
// - UTF-8 Base64URL #code=... deep-link loader & share helper

import { EXAMPLES } from "./examples.js";

const WATCHDOG_TIMEOUT_MS = 5000;
const SOFT_INTERRUPT_GRACE_MS = 400;
const PLAYGROUND_FILENAME = "<playground>.thc";
const MAX_DEEPLINK_CHARS = 32768;
// Worst case: 32,768 BMP UTF-16 code units (e.g. Thai) = 98,304 UTF-8 bytes = 131,072 Base64URL chars
const MAX_DEEPLINK_ENCODED_CHARS = MAX_DEEPLINK_CHARS * 4;
const BASE64URL_RE = /^[A-Za-z0-9_-]+$/;
const DEEPLINK_V1_PREFIX = "v1.";
const OPFS_LEADER_CHANNEL = "thaicode-opfs-leader-v1";

const dom = {
  runtimeStatus: document.getElementById("runtime-status"),
  isolationStatus: document.getElementById("isolation-status"),
  exampleSelect: document.getElementById("example-select"),
  exampleDesc: document.getElementById("example-desc"),
  codeEditor: document.getElementById("code-editor"),
  lineNumbers: document.getElementById("line-numbers"),
  cursorPos: document.getElementById("cursor-pos"),
  runBtn: document.getElementById("run-btn"),
  stopBtn: document.getElementById("stop-btn"),
  clearOutputBtn: document.getElementById("clear-output-btn"),
  shareCodeBtn: document.getElementById("share-code-btn"),
  exitCodeBadge: document.getElementById("exit-code-badge"),
  durationBadge: document.getElementById("duration-badge"),
  watchdogBanner: document.getElementById("watchdog-banner"),
  stdoutOutput: document.getElementById("stdout-output"),
  diagnosticsSection: document.getElementById("diagnostics-section"),
  diagnosticsList: document.getElementById("diagnostics-list"),
  rawStderrDetails: document.getElementById("raw-stderr-details"),
  stderrOutput: document.getElementById("stderr-output"),
  workspaceCount: document.getElementById("workspace-count"),
  workspaceFileList: document.getElementById("workspace-file-list"),
  refreshWsBtn: document.getElementById("refresh-ws-btn"),
  clearWsBtn: document.getElementById("clear-ws-btn"),
  workspacePreviewBox: document.getElementById("workspace-preview-box"),
  previewFilename: document.getElementById("preview-filename"),
  previewContent: document.getElementById("preview-content"),
  closePreviewBtn: document.getElementById("close-preview-btn"),
};

const isCrossOriginIsolated =
  self.crossOriginIsolated === true && typeof SharedArrayBuffer === "function";

let worker = null;
let interruptBuffer = null;
let interruptView = null;
let workerReady = false;
let isRunning = false;
let activeRunId = 0;
let requestCounter = 0;
let watchdogTimer = null;
let hardKillTimer = null;
let opfsLeaderChannel = null;
let isOpfsLeader = true;
const currentTabId =
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `tab-${Date.now()}-${Math.random().toString(16).slice(2)}`;

function setStatusPill(el, text, variantClass) {
  el.textContent = text;
  el.className = `status-pill ${variantClass}`;
}

function updateButtons() {
  dom.runBtn.disabled = !workerReady || isRunning;
  dom.stopBtn.disabled = !isRunning;
  dom.refreshWsBtn.disabled = !workerReady || isRunning;
  dom.clearWsBtn.disabled = !workerReady || isRunning;
}

function showWatchdogBanner(message) {
  dom.watchdogBanner.textContent = message;
  dom.watchdogBanner.classList.remove("hidden");
}

function hideWatchdogBanner() {
  dom.watchdogBanner.textContent = "";
  dom.watchdogBanner.classList.add("hidden");
}

function clearWatchdogTimers() {
  if (watchdogTimer !== null) {
    clearTimeout(watchdogTimer);
    watchdogTimer = null;
  }
  if (hardKillTimer !== null) {
    clearTimeout(hardKillTimer);
    hardKillTimer = null;
  }
}

function updateLineNumbers() {
  const lineCount = dom.codeEditor.value.split("\n").length;
  const nums = [];
  for (let i = 1; i <= lineCount; i += 1) {
    nums.push(String(i));
  }
  dom.lineNumbers.textContent = nums.join("\n");
  dom.lineNumbers.scrollTop = dom.codeEditor.scrollTop;
}

function updateCursorPos() {
  const pos = dom.codeEditor.selectionStart || 0;
  const before = dom.codeEditor.value.slice(0, pos);
  const lines = before.split("\n");
  const line = lines.length;
  const col = Array.from(lines[lines.length - 1]).length + 1;
  dom.cursorPos.textContent = `บรรทัด ${line}, คอลัมน์ ${col}`;
}

function jumpToEditorLocation(targetLine, targetCol) {
  const text = dom.codeEditor.value;
  const lines = text.split("\n");
  const safeLine = Math.max(1, Math.min(lines.length, targetLine));
  let offset = 0;
  for (let i = 0; i < safeLine - 1; i += 1) {
    offset += lines[i].length + 1;
  }
  const lineChars = Array.from(lines[safeLine - 1]);
  const safeColIdx = Math.max(0, Math.min(lineChars.length, (targetCol || 1) - 1));
  const prefixUtf16Len = lineChars.slice(0, safeColIdx).join("").length;
  const finalPos = offset + prefixUtf16Len;

  dom.codeEditor.focus();
  dom.codeEditor.setSelectionRange(finalPos, finalPos);
  updateCursorPos();
}

/**
 * Build a clickable source-line snippet using strictly createTextNode() + <mark>.
 * Slices by Unicode code points via Array.from() so Thai combining marks align 100%.
 */
function buildSnippetButton(spanInfo, isSecondary) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "diag-snippet-btn";
  btn.title = `คลิกเพื่อไปยังบรรทัด ${spanInfo.line} คอลัมน์ ${spanInfo.col}`;
  btn.addEventListener("click", () => {
    jumpToEditorLocation(spanInfo.line, spanInfo.col);
  });

  const lineNo = document.createElement("span");
  lineNo.className = "diag-line-no";
  lineNo.textContent = `${spanInfo.line} |`;

  const codeSpan = document.createElement("span");
  codeSpan.className = "diag-code-line";

  const chars = Array.from(typeof spanInfo.source_line === "string" ? spanInfo.source_line : "");
  const start = Math.max(0, Math.min(chars.length, Number(spanInfo.highlight_start) || 0));
  let end = Math.max(start, Math.min(chars.length, Number(spanInfo.highlight_end) || start));

  const prefixText = chars.slice(0, start).join("");
  if (prefixText) {
    codeSpan.appendChild(document.createTextNode(prefixText));
  }

  const mark = document.createElement("mark");
  mark.className = isSecondary ? "diag-mark diag-mark-secondary" : "diag-mark";

  if (end > start) {
    mark.appendChild(document.createTextNode(chars.slice(start, end).join("")));
  } else if (start < chars.length) {
    end = start + 1;
    mark.appendChild(document.createTextNode(chars[start]));
  } else {
    mark.appendChild(document.createTextNode("⏎"));
  }
  codeSpan.appendChild(mark);

  const suffixText = chars.slice(end).join("");
  if (suffixText) {
    codeSpan.appendChild(document.createTextNode(suffixText));
  }

  btn.appendChild(lineNo);
  btn.appendChild(codeSpan);
  return btn;
}

function renderDiagnostics(diagnostics) {
  dom.diagnosticsList.replaceChildren();
  if (!Array.isArray(diagnostics) || diagnostics.length === 0) {
    dom.diagnosticsSection.classList.add("hidden");
    return;
  }

  for (const diag of diagnostics) {
    const card = document.createElement("article");
    card.className = "diag-card";

    const header = document.createElement("div");
    header.className = "diag-header";

    const codeTag = document.createElement("span");
    codeTag.className = "diag-code";
    codeTag.textContent = `${diag.phase} ${diag.code}`;

    const loc = document.createElement("span");
    loc.className = "diag-loc";
    loc.textContent = `${diag.filename} — บรรทัด ${diag.line} คอลัมน์ ${diag.display_col}`;

    header.appendChild(codeTag);
    header.appendChild(loc);
    card.appendChild(header);

    const msg = document.createElement("p");
    msg.className = "diag-message";
    msg.textContent = diag.message || "";
    card.appendChild(msg);

    if (typeof diag.source_line === "string" && (diag.source_line.length > 0 || diag.phase !== "INTERNAL")) {
      card.appendChild(buildSnippetButton(diag, false));
    }

    if (diag.secondary) {
      const secLabel = document.createElement("p");
      secLabel.className = "diag-secondary-label";
      const labelSuffix = diag.secondary.label ? `: ${diag.secondary.label}` : "";
      secLabel.textContent = `อ้างอิงบรรทัด ${diag.secondary.line} คอลัมน์ ${diag.secondary.display_col}${labelSuffix}`;
      card.appendChild(secLabel);
      card.appendChild(buildSnippetButton(diag.secondary, true));
    }

    if (diag.hint) {
      const hint = document.createElement("p");
      hint.className = "diag-hint";
      hint.textContent = `คำแนะนำ: ${diag.hint}`;
      card.appendChild(hint);
    }

    dom.diagnosticsList.appendChild(card);
  }

  dom.diagnosticsSection.classList.remove("hidden");
}

function renderWorkspaceFiles(files) {
  dom.workspaceFileList.replaceChildren();
  const list = Array.isArray(files) ? files : [];
  dom.workspaceCount.textContent = `${list.length} ไฟล์`;

  if (list.length === 0) {
    const emptyLi = document.createElement("li");
    emptyLi.className = "workspace-empty";
    emptyLi.textContent =
      "ยังไม่มีไฟล์ใน /workspace (ลองรันตัวอย่างที่ 5 เพื่อเขียนไฟล์ JSON/TXT)";
    dom.workspaceFileList.appendChild(emptyLi);
    return;
  }

  for (const item of list) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "workspace-file-btn";
    btn.addEventListener("click", () => {
      requestReadWorkspaceFile(item.path);
    });

    const nameSpan = document.createElement("span");
    nameSpan.textContent = item.path;

    const sizeSpan = document.createElement("span");
    sizeSpan.className = "workspace-file-size";
    sizeSpan.textContent = `${item.size} ไบต์`;

    btn.appendChild(nameSpan);
    btn.appendChild(sizeSpan);
    li.appendChild(btn);
    dom.workspaceFileList.appendChild(li);
  }
}

function renderRunResult(result) {
  dom.exitCodeBadge.textContent = `Exit: ${result.exit_code}`;
  dom.exitCodeBadge.className = result.ok ? "metric-pill metric-ok" : "metric-pill metric-err";
  dom.durationBadge.textContent = `เวลา: ${result.duration_ms} ms`;

  if (result.stdout && result.stdout.length > 0) {
    dom.stdoutOutput.textContent = result.stdout;
    dom.stdoutOutput.classList.remove("console-empty");
  } else {
    dom.stdoutOutput.textContent = result.ok
      ? "(รันสำเร็จ ไม่มีข้อความออก stdout)"
      : "(ไม่มีข้อความออก stdout)";
    dom.stdoutOutput.classList.add("console-empty");
  }

  if (result.interrupted) {
    showWatchdogBanner(
      "หยุดการทำงานเรียบร้อยแล้วผ่าน Soft Interrupt — อินสแตนซ์เอนจินและไฟล์ใน /workspace ยังคงอยู่พร้อมใช้งานต่อทันที"
    );
  }

  renderDiagnostics(result.diagnostics);

  if (result.stderr && result.stderr.length > 0) {
    dom.stderrOutput.textContent = result.stderr;
    dom.rawStderrDetails.classList.remove("hidden");
  } else {
    dom.stderrOutput.textContent = "";
    dom.rawStderrDetails.classList.add("hidden");
  }

  renderWorkspaceFiles(result.workspace_files);
}

function clearOutputDisplay() {
  hideWatchdogBanner();
  dom.exitCodeBadge.textContent = "Exit: —";
  dom.exitCodeBadge.className = "metric-pill";
  dom.durationBadge.textContent = "เวลา: —";
  dom.stdoutOutput.textContent = 'ยังไม่มีผลลัพธ์ — กดปุ่ม "รันโค้ด" เพื่อเริ่มต้น';
  dom.stdoutOutput.classList.add("console-empty");
  dom.diagnosticsList.replaceChildren();
  dom.diagnosticsSection.classList.add("hidden");
  dom.stderrOutput.textContent = "";
  dom.rawStderrDetails.classList.add("hidden");
}

function hardTerminateAndReboot(reasonText) {
  clearWatchdogTimers();
  if (worker) {
    worker.terminate();
    worker = null;
  }
  workerReady = false;
  isRunning = false;
  activeRunId += 1;

  dom.exitCodeBadge.textContent = "Exit: 70";
  dom.exitCodeBadge.className = "metric-pill metric-err";
  dom.durationBadge.textContent = "เวลา: หยุดบังคับ";
  showWatchdogBanner(
    `${reasonText} — สั่งยุติ Web Worker ทันที (worker.terminate) และกำลังรีบูตรันไทม์ ThaiCode ใหม่อัตโนมัติ...`
  );
  setStatusPill(dom.runtimeStatus, "กำลังรีบูต Worker...", "status-warn");
  updateButtons();
  bootWorker();
}

function requestStopExecution(reasonText) {
  if (!isRunning) {
    return;
  }
  clearWatchdogTimers();

  if (interruptView) {
    Atomics.store(interruptView, 0, 2);
    setStatusPill(dom.runtimeStatus, "กำลังส่งสัญญาณหยุด (Soft Interrupt)...", "status-warn");
    hardKillTimer = setTimeout(() => {
      hardTerminateAndReboot(`${reasonText} (Soft Interrupt ไม่ตอบสนองภายใน ${SOFT_INTERRUPT_GRACE_MS} ms)`);
    }, SOFT_INTERRUPT_GRACE_MS);
  } else {
    hardTerminateAndReboot(`${reasonText} (โหมด Fallback ไม่มี SharedArrayBuffer)`);
  }
}

const PREFERRED_ENGINE =
  typeof self !== "undefined" && self.location
    ? new URLSearchParams(self.location.search).get("engine") || "wasm"
    : "wasm";
let activeEngine = PREFERRED_ENGINE === "pyodide" ? "pyodide" : "wasm";

function bootWorker() {
  if (worker) {
    worker.terminate();
    worker = null;
  }
  workerReady = false;
  updateButtons();

  interruptBuffer = isCrossOriginIsolated ? new SharedArrayBuffer(4) : null;
  interruptView = interruptBuffer ? new Int32Array(interruptBuffer) : null;

  const workerUrl =
    activeEngine === "pyodide"
      ? new URL("./pyodide-worker.js", import.meta.url)
      : new URL("./thaicode-wasm-worker.js", import.meta.url);
  worker = new Worker(workerUrl, {
    type: "module",
  });

  worker.onmessage = (event) => {
    const msg = event.data || {};
    switch (msg.type) {
      case "status":
        setStatusPill(dom.runtimeStatus, msg.message || "กำลังโหลด...", "status-loading");
        break;
      case "ready":
        workerReady = true;
        setStatusPill(
          dom.runtimeStatus,
          msg.engine === "rust-wasm"
            ? "พร้อมใช้งาน (ThaiCode Rust WASM v2.1.1)"
            : `พร้อมใช้งาน (Pyodide / Python ${msg.pythonVersion})`,
          "status-ready"
        );
        if (!isOpfsLeader && worker) {
          worker.postMessage({ type: "pause_vfs", requestId: ++requestCounter });
        }
        updateButtons();
        requestListWorkspaceFiles();
        break;
      case "vfs_warning":
        showWatchdogBanner(
          msg.message ||
            "คำเตือนพื้นที่เก็บข้อมูล OPFS: ไม่สามารถเข้าถึงพื้นที่จัดเก็บถาวรได้ (เช่น โหมดส่วนตัวหรือถูกแท็บอื่นล็อก) — กรุณาคัดลอกโค้ดเก็บไว้ก่อนปิดแท็บ"
        );
        break;
      case "run_result":
        if (msg.runId !== activeRunId) {
          return;
        }
        clearWatchdogTimers();
        isRunning = false;
        setStatusPill(dom.runtimeStatus, "พร้อมใช้งาน", "status-ready");
        renderRunResult(msg.result);
        updateButtons();
        break;
      case "workspace_list":
        renderWorkspaceFiles(msg.payload?.workspace_files || []);
        break;
      case "workspace_file":
        if (msg.payload?.ok) {
          dom.previewFilename.textContent = `/workspace/${msg.payload.path} (${msg.payload.size} ไบต์)`;
          dom.previewContent.textContent = msg.payload.content;
          dom.workspacePreviewBox.classList.remove("hidden");
        } else {
          showWatchdogBanner(`ไม่สามารถเปิดไฟล์ได้: ${msg.payload?.error || "ไม่ทราบสาเหตุ"}`);
        }
        break;
      case "workspace_cleared":
        dom.workspacePreviewBox.classList.add("hidden");
        renderWorkspaceFiles(msg.payload?.workspace_files || []);
        break;
      case "worker_error":
        clearWatchdogTimers();
        isRunning = false;
        setStatusPill(dom.runtimeStatus, "เกิดข้อผิดพลาดใน Worker", "status-error");
        showWatchdogBanner(`ข้อผิดพลาดจาก Web Worker: ${msg.message || "ไม่ทราบสาเหตุ"}`);
        updateButtons();
        break;
      default:
        break;
    }
  };

  worker.onerror = (errEvent) => {
    clearWatchdogTimers();
    isRunning = false;
    workerReady = false;
    setStatusPill(dom.runtimeStatus, "โหลด Worker ล้มเหลว", "status-error");
    showWatchdogBanner(
      `ไม่สามารถเริ่ม Web Worker ได้: ${errEvent.message || "ตรวจสอบการเชื่อมต่ออินเทอร์เน็ตหรือเปิดผ่าน scripts/serve_web_local.py"}`
    );
    updateButtons();
  };

  setStatusPill(dom.runtimeStatus, "กำลังเริ่มต้น Web Worker...", "status-loading");
  worker.postMessage({
    type: "init",
    interruptBuffer,
  });
}

function runCurrentCode() {
  if (!workerReady || isRunning || !worker) {
    return;
  }
  hideWatchdogBanner();
  isRunning = true;
  activeRunId += 1;
  const thisRunId = activeRunId;

  setStatusPill(dom.runtimeStatus, "กำลังประมวลผล...", "status-running");
  updateButtons();

  clearWatchdogTimers();
  watchdogTimer = setTimeout(() => {
    if (isRunning && activeRunId === thisRunId) {
      requestStopExecution(`เกินเวลาการทำงานสูงสุด ${WATCHDOG_TIMEOUT_MS / 1000} วินาที (Watchdog)`);
    }
  }, WATCHDOG_TIMEOUT_MS);

  worker.postMessage({
    type: "run",
    runId: thisRunId,
    source: dom.codeEditor.value,
    filename: PLAYGROUND_FILENAME,
  });
}

function requestListWorkspaceFiles() {
  if (!workerReady || !worker) {
    return;
  }
  requestCounter += 1;
  worker.postMessage({ type: "list_files", requestId: requestCounter });
}

function requestReadWorkspaceFile(relPath) {
  if (!workerReady || !worker) {
    return;
  }
  requestCounter += 1;
  worker.postMessage({ type: "read_file", requestId: requestCounter, path: relPath });
}

function requestClearWorkspace() {
  if (!workerReady || isRunning || !worker) {
    return;
  }
  requestCounter += 1;
  worker.postMessage({ type: "clear_workspace", requestId: requestCounter });
}

function encodeBytesToBase64Url(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function decodeBase64UrlToBytes(encoded) {
  if (
    !encoded ||
    encoded.length > MAX_DEEPLINK_ENCODED_CHARS ||
    encoded.length % 4 === 1 ||
    !BASE64URL_RE.test(encoded)
  ) {
    return null;
  }
  const normalized = encoded.replace(/-/g, "+").replace(/_/g, "/");
  const padLen = (4 - (normalized.length % 4)) % 4;
  const padded = normalized + "=".repeat(padLen);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function encodeCodeToBase64Url(source) {
  const bytes = new TextEncoder().encode(source);
  return encodeBytesToBase64Url(bytes);
}

function decodeBase64UrlToCode(encoded) {
  const bytes = decodeBase64UrlToBytes(encoded);
  if (bytes === null) {
    return null;
  }
  const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  if (text.length > MAX_DEEPLINK_CHARS) {
    return null;
  }
  return text;
}

const MAX_DEEPLINK_BYTES = MAX_DEEPLINK_CHARS * 4;

async function readStreamWithByteCap(readable, maxBytes) {
  const reader = readable.getReader();
  const chunks = [];
  let total = 0;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      if (!value || value.byteLength === 0) {
        continue;
      }
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel();
        return null;
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return merged;
}

async function encodeCompressedCodeV1(source) {
  const rawBytes = new TextEncoder().encode(source);
  if (rawBytes.byteLength > MAX_DEEPLINK_BYTES) {
    return null;
  }
  if (typeof CompressionStream !== "function") {
    return encodeBytesToBase64Url(rawBytes);
  }
  const cs = new CompressionStream("deflate-raw");
  const writer = cs.writable.getWriter();
  // Drain readable concurrently with writable to eliminate WHATWG Stream backpressure deadlock
  const readPromise = readStreamWithByteCap(cs.readable, MAX_DEEPLINK_BYTES);
  const writePromise = (async () => {
    try {
      await writer.write(rawBytes);
      await writer.close();
    } catch {
      // Ignored if reader cancelled due to cap overflow
    }
  })();
  const [compressed] = await Promise.all([readPromise, writePromise]);
  if (compressed === null) {
    return null;
  }
  return `${DEEPLINK_V1_PREFIX}${encodeBytesToBase64Url(compressed)}`;
}

async function decodeCompressedCodeV1(payload) {
  if (typeof DecompressionStream !== "function") {
    return null;
  }
  const rawBody = payload.slice(DEEPLINK_V1_PREFIX.length);
  const compressed = decodeBase64UrlToBytes(rawBody);
  if (compressed === null) {
    return null;
  }
  const ds = new DecompressionStream("deflate-raw");
  const writer = ds.writable.getWriter();
  // Concurrent chunked read with hard byte ceiling prevents both backpressure deadlock & deflate-bomb OOM
  const readPromise = readStreamWithByteCap(ds.readable, MAX_DEEPLINK_BYTES);
  const writePromise = (async () => {
    try {
      await writer.write(compressed);
      await writer.close();
    } catch {
      // Ignored if reader cancelled early upon hitting MAX_DEEPLINK_BYTES
    }
  })();
  const [decompressed] = await Promise.all([readPromise, writePromise]);
  if (decompressed === null) {
    return null;
  }
  const text = new TextDecoder("utf-8", { fatal: true }).decode(decompressed);
  if (text.length > MAX_DEEPLINK_CHARS) {
    return null;
  }
  return text;
}

async function loadCodeFromUrlHash() {
  const hash = window.location.hash || "";
  if (!hash || hash.length < 6) {
    return false;
  }
  try {
    const params = new URLSearchParams(hash.slice(1));
    const encoded = params.get("code");
    if (!encoded) {
      return false;
    }
    const decoded = encoded.startsWith(DEEPLINK_V1_PREFIX)
      ? await decodeCompressedCodeV1(encoded)
      : decodeBase64UrlToCode(encoded);
    if (decoded === null) {
      return false;
    }
    dom.codeEditor.value = decoded;
    dom.codeEditor.scrollTop = 0;
    dom.exampleDesc.textContent = encoded.startsWith(DEEPLINK_V1_PREFIX)
      ? "โหลดโค้ดจากลิงก์แชร์บีบอัด (#code=v1....)"
      : "โหลดโค้ดจากลิงก์แชร์ (#code=...)";
    updateLineNumbers();
    updateCursorPos();
    return true;
  } catch {
    return false;
  }
}

async function shareCurrentCodeLink() {
  const source = dom.codeEditor.value || "";
  if (source.length > MAX_DEEPLINK_CHARS) {
    showWatchdogBanner("โค้ดยาวเกินขีดจำกัดสำหรับสร้างลิงก์แชร์");
    return;
  }
  let encoded;
  try {
    encoded = await encodeCompressedCodeV1(source);
  } catch {
    encoded = encodeCodeToBase64Url(source);
  }
  if (!encoded || encoded.length > MAX_DEEPLINK_ENCODED_CHARS) {
    showWatchdogBanner("โค้ดที่เข้ารหัสแล้วยาวเกินขีดจำกัดสำหรับสร้างลิงก์แชร์");
    return;
  }
  const targetHash = `#code=${encoded}`;
  if (window.history && typeof window.history.replaceState === "function") {
    window.history.replaceState(null, "", targetHash);
  } else {
    window.location.hash = targetHash;
  }
  const shareUrl = `${window.location.origin}${window.location.pathname}${targetHash}`;
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    navigator.clipboard
      .writeText(shareUrl)
      .then(() => {
        showWatchdogBanner("คัดลอกลิงก์แชร์โค้ด (#code=v1....) เรียบร้อยแล้ว");
      })
      .catch(() => {
        showWatchdogBanner("อัปเดตลิงก์ #code=v1.... บนแถบที่อยู่แล้ว สามารถคัดลอก URL ได้ทันที");
      });
  } else {
    showWatchdogBanner("อัปเดตลิงก์ #code=v1.... บนแถบที่อยู่แล้ว สามารถคัดลอก URL ได้ทันที");
  }
}

/**
 * Multi-tab OPFS `opfs-sahpool` Leader Election via BroadcastChannel (DR-V21-03).
 * Never falls back silently to in-memory: if another tab owns OPFS, pauses local
 * OPFS writes and surfaces an explicit Thai warning banner immediately.
 */
function initOpfsLeaderElection() {
  if (typeof BroadcastChannel !== "function") {
    return;
  }
  try {
    opfsLeaderChannel = new BroadcastChannel(OPFS_LEADER_CHANNEL);
    opfsLeaderChannel.onmessage = (event) => {
      const msg = event.data || {};
      if (msg.tabId === currentTabId) {
        return;
      }
      if (msg.type === "leader_probe" && isOpfsLeader) {
        opfsLeaderChannel.postMessage({ type: "leader_ack", tabId: currentTabId });
      } else if (msg.type === "leader_ack" && isOpfsLeader) {
        isOpfsLeader = false;
        if (worker) {
          worker.postMessage({ type: "pause_vfs", requestId: ++requestCounter });
        }
        showWatchdogBanner(
          "ตรวจพบแท็บ ThaiCode Playground อื่นกำลังถือสิทธิ์ฐานข้อมูล OPFS อยู่ — แท็บนี้สลับเข้าโหมดหยุดเขียน OPFS ชั่วคราว (ไม่เขียนทับข้อมูลข้ามแท็บ)"
        );
      } else if (msg.type === "leader_release" && !isOpfsLeader) {
        isOpfsLeader = true;
        if (worker) {
          worker.postMessage({ type: "unpause_vfs", requestId: ++requestCounter });
        }
        hideWatchdogBanner();
      }
    };
    opfsLeaderChannel.postMessage({ type: "leader_probe", tabId: currentTabId });
    window.addEventListener("beforeunload", () => {
      if (isOpfsLeader && opfsLeaderChannel) {
        opfsLeaderChannel.postMessage({ type: "leader_release", tabId: currentTabId });
      }
    });
  } catch {
    showWatchdogBanner("ไม่สามารถเปิด BroadcastChannel สำหรับประสานสิทธิ์ OPFS ข้ามแท็บได้");
  }
}

function loadExampleById(exampleId) {
  const found = EXAMPLES.find((item) => item.id === exampleId) || EXAMPLES[0];
  if (!found) {
    return;
  }
  dom.exampleSelect.value = found.id;
  dom.exampleDesc.textContent = found.description;
  dom.codeEditor.value = found.code;
  dom.codeEditor.scrollTop = 0;
  updateLineNumbers();
  updateCursorPos();
}

function populateExamples() {
  dom.exampleSelect.replaceChildren();
  for (const item of EXAMPLES) {
    const opt = document.createElement("option");
    opt.value = item.id;
    opt.textContent = item.title;
    dom.exampleSelect.appendChild(opt);
  }
  if (EXAMPLES.length > 0) {
    loadExampleById(EXAMPLES[0].id);
  }
}

function bindEvents() {
  dom.exampleSelect.addEventListener("change", () => {
    loadExampleById(dom.exampleSelect.value);
  });

  dom.runBtn.addEventListener("click", runCurrentCode);

  dom.stopBtn.addEventListener("click", () => {
    requestStopExecution("ผู้ใช้กดปุ่มหยุดการทำงาน");
  });

  dom.clearOutputBtn.addEventListener("click", clearOutputDisplay);
  if (dom.shareCodeBtn) {
    dom.shareCodeBtn.addEventListener("click", shareCurrentCodeLink);
  }
  window.addEventListener("hashchange", () => {
    loadCodeFromUrlHash();
  });
  dom.refreshWsBtn.addEventListener("click", requestListWorkspaceFiles);
  dom.clearWsBtn.addEventListener("click", requestClearWorkspace);
  dom.closePreviewBtn.addEventListener("click", () => {
    dom.workspacePreviewBox.classList.add("hidden");
  });

  dom.codeEditor.addEventListener("input", () => {
    updateLineNumbers();
    updateCursorPos();
  });

  dom.codeEditor.addEventListener("scroll", () => {
    dom.lineNumbers.scrollTop = dom.codeEditor.scrollTop;
  });

  dom.codeEditor.addEventListener("click", updateCursorPos);
  dom.codeEditor.addEventListener("keyup", updateCursorPos);

  dom.codeEditor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      runCurrentCode();
      return;
    }

    if (event.key === "Tab") {
      event.preventDefault();
      const start = dom.codeEditor.selectionStart;
      const end = dom.codeEditor.selectionEnd;
      const value = dom.codeEditor.value;
      dom.codeEditor.value = `${value.slice(0, start)}    ${value.slice(end)}`;
      dom.codeEditor.selectionStart = start + 4;
      dom.codeEditor.selectionEnd = start + 4;
      updateLineNumbers();
      updateCursorPos();
    }
  });
}

function bootstrap() {
  if (isCrossOriginIsolated) {
    setStatusPill(
      dom.isolationStatus,
      "Cross-Origin Isolated: พร้อม (Soft Interrupt)",
      "status-ready"
    );
  } else {
    setStatusPill(
      dom.isolationStatus,
      "Cross-Origin Isolated: ไม่เปิด (Fallback Terminate)",
      "status-warn"
    );
  }

  populateExamples();
  loadCodeFromUrlHash();
  bindEvents();
  initOpfsLeaderElection();
  bootWorker();
}

bootstrap();
