/**
 * Zero-Dependency Native stdio LSP 3.17 Client for ThaiCode v2.1.0 (`thc lsp`).
 * Communicates strictly via UTF-8 byte `Content-Length: N\r\n\r\n` framing.
 * Supports full document sync, Bilingual Inlay Hints (`textDocument/inlayHint`),
 * server-driven `workspace/inlayHint/refresh`, and a 5-crash/180s Crash Guard.
 */
import { ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import * as vscode from "vscode";

interface PendingRequest {
  resolve: (value: unknown) => void;
  reject: (err: Error) => void;
}

export interface LspInlayHintDto {
  position: { line: number; character: number };
  label: string;
  paddingLeft?: boolean;
  paddingRight?: boolean;
  tooltip?: string;
}

const CRASH_LIMIT = 5;
const CRASH_WINDOW_MS = 180_000;
const RESTART_DELAY_MS = 1_000;

export class ThaiCodeLspClient implements vscode.Disposable {
  private proc: ChildProcessWithoutNullStreams | null = null;
  private nextId = 1;
  private pending = new Map<number, PendingRequest>();
  private rxBuf: Buffer = Buffer.alloc(0);
  private initialized = false;
  private disposed = false;
  private crashTimestamps: number[] = [];
  private restartTimer: NodeJS.Timeout | null = null;
  private readonly diagnostics: vscode.DiagnosticCollection;
  private readonly inlayRefreshEmitter = new vscode.EventEmitter<void>();
  public readonly onDidRequestInlayHintRefresh: vscode.Event<void> =
    this.inlayRefreshEmitter.event;

  constructor(
    private readonly executablePath: string,
    diagnostics: vscode.DiagnosticCollection
  ) {
    this.diagnostics = diagnostics;
  }

  public start(): void {
    if (this.proc || this.disposed) {
      return;
    }
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }
    const now = Date.now();
    this.crashTimestamps = this.crashTimestamps.filter((ts) => now - ts <= CRASH_WINDOW_MS);
    if (this.crashTimestamps.length >= CRASH_LIMIT) {
      void vscode.window.showWarningMessage(
        "ThaiCode LSP หยุดการทำงานชั่วคราวเนื่องจากขัดข้องซ้ำ >= 5 ครั้งใน 180 วินาที (Crash Guard)"
      );
      return;
    }
    const child = spawn(this.executablePath, ["lsp"], {
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });
    this.proc = child;
    this.rxBuf = Buffer.alloc(0);
    // Drain stderr continuously so >64 KiB diagnostic logs never deadlock the LSP child process
    child.stderr.resume();
    child.stdin.on("error", () => {
      // Prevent uncaught EPIPE errors if the child exits while writing a frame
    });
    child.stdout.on("data", (chunk: Buffer) => this.onStdoutData(chunk));
    child.on("error", (err) => {
      this.initialized = false;
      this.proc = null;
      this.rxBuf = Buffer.alloc(0);
      for (const [, p] of this.pending) {
        p.reject(new Error(`ThaiCode LSP spawn error: ${err.message}`));
      }
      this.pending.clear();
    });
    child.on("exit", (code) => {
      this.initialized = false;
      this.proc = null;
      this.rxBuf = Buffer.alloc(0);
      for (const [, p] of this.pending) {
        p.reject(new Error("ThaiCode LSP process exited"));
      }
      this.pending.clear();
      if (!this.disposed && code !== 0) {
        const ts = Date.now();
        this.crashTimestamps.push(ts);
        this.crashTimestamps = this.crashTimestamps.filter((t) => ts - t <= CRASH_WINDOW_MS);
        if (this.crashTimestamps.length >= CRASH_LIMIT) {
          void vscode.window.showWarningMessage(
            "ThaiCode LSP หยุดรีสตาร์ตอัตโนมัติ (ขัดข้อง >= 5 ครั้งใน 180 วินาที)"
          );
        } else {
          this.restartTimer = setTimeout(() => {
            this.restartTimer = null;
            if (!this.disposed) {
              this.start();
            }
          }, RESTART_DELAY_MS);
        }
      }
    });

    const bilingualMode = vscode.workspace
      .getConfiguration("thaicode")
      .get<string>("bilingual.mode", "native");

    void this.sendRequest("initialize", {
      processId: process.pid,
      rootUri: vscode.workspace.workspaceFolders?.[0]?.uri.toString() ?? null,
      initializationOptions: { bilingualMode },
      capabilities: {
        general: { positionEncodings: ["utf-16"] },
        workspace: { inlayHint: { refreshSupport: true } },
      },
    })
      .then(() => {
        this.initialized = true;
        this.sendNotification("initialized", {});
        for (const doc of vscode.workspace.textDocuments) {
          if (doc.languageId === "thaicode") {
            this.didOpenDocument(doc);
          }
        }
        this.inlayRefreshEmitter.fire();
      })
      .catch(() => {
        this.initialized = false;
      });
  }

  public didOpenDocument(doc: vscode.TextDocument): void {
    if (!this.isReady() || doc.languageId !== "thaicode") {
      return;
    }
    this.sendNotification("textDocument/didOpen", {
      textDocument: {
        uri: doc.uri.toString(),
        languageId: doc.languageId,
        version: doc.version,
        text: doc.getText(),
      },
    });
  }

  public didChangeDocument(doc: vscode.TextDocument): void {
    if (!this.isReady() || doc.languageId !== "thaicode") {
      return;
    }
    this.sendNotification("textDocument/didChange", {
      textDocument: {
        uri: doc.uri.toString(),
        version: doc.version,
      },
      contentChanges: [{ text: doc.getText() }],
    });
  }

  public didCloseDocument(doc: vscode.TextDocument): void {
    if (!this.isReady() || doc.languageId !== "thaicode") {
      return;
    }
    this.sendNotification("textDocument/didClose", {
      textDocument: { uri: doc.uri.toString() },
    });
  }

  public async requestInlayHints(
    doc: vscode.TextDocument,
    range: vscode.Range
  ): Promise<vscode.InlayHint[]> {
    if (!this.isReady() || doc.languageId !== "thaicode") {
      return [];
    }
    try {
      const raw = await this.sendRequest("textDocument/inlayHint", {
        textDocument: { uri: doc.uri.toString(), version: doc.version },
        range: {
          start: { line: range.start.line, character: range.start.character },
          end: { line: range.end.line, character: range.end.character },
        },
      });
      if (!Array.isArray(raw)) {
        return [];
      }
      return (raw as LspInlayHintDto[]).map((h) => {
        const pos = new vscode.Position(
          Number(h.position?.line ?? 0),
          Number(h.position?.character ?? 0)
        );
        const hint = new vscode.InlayHint(pos, String(h.label ?? ""));
        hint.paddingLeft = Boolean(h.paddingLeft);
        hint.paddingRight = Boolean(h.paddingRight);
        if (typeof h.tooltip === "string" && h.tooltip.length > 0) {
          hint.tooltip = h.tooltip;
        }
        return hint;
      });
    } catch {
      return [];
    }
  }

  public updateBilingualMode(mode: string): void {
    if (!this.isReady()) {
      return;
    }
    this.sendNotification("workspace/didChangeConfiguration", {
      settings: { thaicode: { bilingual: { mode } } },
    });
  }

  public isReady(): boolean {
    return this.initialized && this.proc !== null;
  }

  public sendNotification(method: string, params: unknown): void {
    if (!this.proc) {
      return;
    }
    this.writeMessage({ jsonrpc: "2.0", method, params });
  }

  public sendRequest(method: string, params: unknown): Promise<unknown> {
    if (!this.proc) {
      return Promise.reject(new Error("LSP not started"));
    }
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.writeMessage({ jsonrpc: "2.0", id, method, params });
    });
  }

  private writeMessage(payload: unknown): void {
    if (!this.proc) {
      return;
    }
    const body = Buffer.from(JSON.stringify(payload), "utf8");
    const header = Buffer.from(`Content-Length: ${body.byteLength}\r\n\r\n`, "ascii");
    this.proc.stdin.write(Buffer.concat([header, body]));
  }

  private onStdoutData(chunk: Buffer): void {
    this.rxBuf = Buffer.concat([this.rxBuf, chunk]);
    while (true) {
      const sepIdx = this.rxBuf.indexOf("\r\n\r\n");
      if (sepIdx < 0) {
        return;
      }
      const headerStr = this.rxBuf.subarray(0, sepIdx).toString("ascii");
      const m = /Content-Length:\s*(\d+)/i.exec(headerStr);
      if (!m) {
        this.rxBuf = this.rxBuf.subarray(sepIdx + 4);
        continue;
      }
      const len = Number.parseInt(m[1], 10);
      const bodyStart = sepIdx + 4;
      if (this.rxBuf.byteLength < bodyStart + len) {
        return;
      }
      const bodyBytes = this.rxBuf.subarray(bodyStart, bodyStart + len);
      this.rxBuf = this.rxBuf.subarray(bodyStart + len);
      try {
        const msg = JSON.parse(bodyBytes.toString("utf8")) as Record<string, unknown>;
        this.dispatchMessage(msg);
      } catch {
        // Ignore malformed JSON frame
      }
    }
  }

  private dispatchMessage(msg: Record<string, unknown>): void {
    // 1. Response to an outstanding client->server request
    if (
      typeof msg.id === "number" &&
      typeof msg.method !== "string" &&
      this.pending.has(msg.id)
    ) {
      const p = this.pending.get(msg.id)!;
      this.pending.delete(msg.id);
      if (msg.error) {
        p.reject(new Error(JSON.stringify(msg.error)));
      } else {
        p.resolve(msg.result);
      }
      return;
    }

    // 2. Server->client `workspace/inlayHint/refresh` request (LSP 3.17)
    if (msg.method === "workspace/inlayHint/refresh") {
      this.inlayRefreshEmitter.fire();
      if (msg.id !== undefined) {
        this.writeMessage({ jsonrpc: "2.0", id: msg.id, result: null });
      }
      return;
    }

    // 3. Server->client `textDocument/publishDiagnostics` notification
    if (
      msg.method === "textDocument/publishDiagnostics" &&
      msg.params &&
      typeof msg.params === "object"
    ) {
      const p = msg.params as { uri?: string; diagnostics?: Array<Record<string, unknown>> };
      if (typeof p.uri === "string" && Array.isArray(p.diagnostics)) {
        const uri = vscode.Uri.parse(p.uri);
        const mapped = p.diagnostics.map((d) => {
          const r = (d.range || {}) as {
            start?: { line?: number; character?: number };
            end?: { line?: number; character?: number };
          };
          const range = new vscode.Range(
            r.start?.line ?? 0,
            r.start?.character ?? 0,
            r.end?.line ?? 0,
            r.end?.character ?? 1
          );
          const diag = new vscode.Diagnostic(
            range,
            String(d.message ?? ""),
            vscode.DiagnosticSeverity.Error
          );
          diag.source = "thaicode-lsp";
          if (typeof d.code === "string" || typeof d.code === "number") {
            diag.code = String(d.code);
          }
          return diag;
        });
        this.diagnostics.set(uri, mapped);
      }
    }
  }

  public dispose(): void {
    this.disposed = true;
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }
    this.inlayRefreshEmitter.dispose();
    if (this.proc) {
      try {
        this.sendNotification("exit", null);
      } catch {
        // ignore
      }
      this.proc.kill();
      this.proc = null;
    }
    this.initialized = false;
    this.pending.clear();
  }
}
