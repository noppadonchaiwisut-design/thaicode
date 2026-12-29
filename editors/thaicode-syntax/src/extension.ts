import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";
import {
  DEFAULT_DOCS_BASE_URL,
  buildErrorDocUrl,
  codePointColToUtf16Offset,
  expandZeroWidthSpanForThai,
  sanitizeDocsBaseUrl,
} from "./utf16_mapper";
import { registerThaiCodeTestController } from "./test_controller";
import { ThaiCodeLspClient } from "./lsp_client";
import { registerThaiCodeDebugAdapter } from "./dap_adapter";
import { registerVirtualEnglishView } from "./bilingual_view";

interface CliDiagnosticSpan {
  line: number;
  end_line: number;
  col: number;
  end_col: number;
  display_col?: number;
  byte_start?: number;
  byte_end?: number;
}

interface CliDiagnosticSecondarySpan extends CliDiagnosticSpan {
  file?: string | null;
  label?: string;
}

interface CliDiagnosticItem {
  code: string;
  severity: string;
  stage: string;
  message: string;
  file?: string | null;
  span?: CliDiagnosticSpan | null;
  hint?: string;
  found?: string | null;
  expected?: string[];
  applicability?: string;
  replacement?: string | null;
  doc_ref?: string | null;
  secondary_span?: CliDiagnosticSecondarySpan | null;
}

interface CliCheckPayload {
  schema_version: string;
  command: string;
  ok: boolean;
  exit_code: number;
  truncated?: boolean;
  suppressed_codes?: string[];
  diagnostics: CliDiagnosticItem[];
}

const DEBOUNCE_MS = 350;
const MAX_STDOUT_BYTES = 1024 * 1024;
const MAX_STDIN_BYTES = 2 * 1024 * 1024;

function isSupportedThaiCodeDoc(doc: vscode.TextDocument): boolean {
  return (
    doc.languageId === "thaicode" &&
    (doc.uri.scheme === "file" || doc.uri.scheme === "untitled")
  );
}

function resolveThcExecutable(resourceUri: vscode.Uri): string | null {
  const config = vscode.workspace.getConfiguration("thaicode", resourceUri);
  if (vscode.workspace.isTrusted) {
    const customPath = (config.get<string>("executablePath") || "").trim();
    if (customPath) {
      return customPath;
    }
  }

  if (process.platform === "win32") {
    const localAppData = process.env.LOCALAPPDATA;
    if (localAppData) {
      const defaultPerUser = path.join(
        localAppData,
        "Programs",
        "ThcLang",
        "bin",
        "thc.exe"
      );
      if (fs.existsSync(defaultPerUser)) {
        return defaultPerUser;
      }
    }
  }

  return "thc";
}

function mapSeverity(sev: string): vscode.DiagnosticSeverity {
  if (sev === "warning") {
    return vscode.DiagnosticSeverity.Warning;
  }
  if (sev === "info" || sev === "information") {
    return vscode.DiagnosticSeverity.Information;
  }
  return vscode.DiagnosticSeverity.Error;
}

function spanToVsCodeRange(
  doc: vscode.TextDocument,
  span: CliDiagnosticSpan
): vscode.Range {
  if (doc.lineCount <= 0) {
    return new vscode.Range(0, 0, 0, 0);
  }
  const startLineIdx = Math.max(0, Math.min(span.line - 1, doc.lineCount - 1));
  const endLineIdx = Math.max(
    startLineIdx,
    Math.min((span.end_line || span.line) - 1, doc.lineCount - 1)
  );
  const startLineText = doc.lineAt(startLineIdx).text;
  const endLineText = doc.lineAt(endLineIdx).text;

  const rawStart = codePointColToUtf16Offset(startLineText, span.col);
  const rawEnd = codePointColToUtf16Offset(endLineText, span.end_col);

  if (startLineIdx === endLineIdx) {
    const expanded = expandZeroWidthSpanForThai(startLineText, rawStart, rawEnd);
    return new vscode.Range(startLineIdx, expanded.start, endLineIdx, expanded.end);
  }
  if (rawEnd === 0) {
    // Span ends right at column 1 of endLineIdx (e.g. a NEWLINE token or multi-line block):
    // clamp cleanly onto the end of the preceding line without losing intermediate lines.
    const clampedEndLine = endLineIdx - 1;
    if (clampedEndLine === startLineIdx) {
      const expanded = expandZeroWidthSpanForThai(
        startLineText,
        rawStart,
        startLineText.length
      );
      return new vscode.Range(startLineIdx, expanded.start, startLineIdx, expanded.end);
    }
    const clampedLineText = doc.lineAt(clampedEndLine).text;
    return new vscode.Range(startLineIdx, rawStart, clampedEndLine, clampedLineText.length);
  }
  return new vscode.Range(startLineIdx, rawStart, endLineIdx, rawEnd);
}

function toVsCodeDiagnostics(
  doc: vscode.TextDocument,
  items: CliDiagnosticItem[],
  docsBaseUrl: string
): vscode.Diagnostic[] {
  const result: vscode.Diagnostic[] = [];
  for (const item of items) {
    const range = item.span
      ? spanToVsCodeRange(doc, item.span)
      : new vscode.Range(0, 0, 0, 0);

    const fullMsg = item.hint ? `${item.message}\nคำแนะนำ: ${item.hint}` : item.message;
    const diag = new vscode.Diagnostic(range, fullMsg, mapSeverity(item.severity));
    diag.source = "ThaiCode";
    diag.code = {
      value: item.code,
      target: vscode.Uri.parse(buildErrorDocUrl(docsBaseUrl, item.code)),
    };

    if (
      item.secondary_span &&
      (!item.secondary_span.file || item.secondary_span.file === item.file)
    ) {
      const secRange = spanToVsCodeRange(doc, item.secondary_span);
      const secLabel =
        (item.secondary_span.label || "").trim() || "อ้างอิงตำแหน่งที่เกี่ยวข้อง";
      diag.relatedInformation = [
        new vscode.DiagnosticRelatedInformation(
          new vscode.Location(doc.uri, secRange),
          secLabel
        ),
      ];
    }

    result.push(diag);
  }
  return result;
}

export function activate(context: vscode.ExtensionContext): void {
  const collection = vscode.languages.createDiagnosticCollection("thaicode");
  const pendingTimers = new Map<string, NodeJS.Timeout>();
  const activeControllers = new Map<string, AbortController>();

  function cancelInFlight(uriKey: string): void {
    const timer = pendingTimers.get(uriKey);
    if (timer !== undefined) {
      clearTimeout(timer);
      pendingTimers.delete(uriKey);
    }
    const prev = activeControllers.get(uriKey);
    if (prev !== undefined) {
      prev.abort();
      activeControllers.delete(uriKey);
    }
  }

  function runDiagnostics(doc: vscode.TextDocument): void {
    if (!isSupportedThaiCodeDoc(doc)) {
      return;
    }

    const config = vscode.workspace.getConfiguration("thaicode", doc.uri);
    if (!config.get<boolean>("diagnostics.enabled", true)) {
      collection.delete(doc.uri);
      return;
    }

    const exe = resolveThcExecutable(doc.uri);
    if (!exe) {
      return;
    }

    const sourceText = doc.getText();
    if (Buffer.byteLength(sourceText, "utf-8") > MAX_STDIN_BYTES) {
      collection.delete(doc.uri);
      return;
    }

    const rawTimeout = config.get<number>("diagnostics.timeoutSeconds", 5);
    const timeoutSec = Number.isFinite(rawTimeout)
      ? Math.max(0.5, Math.min(30, rawTimeout))
      : 5;
    const docsBaseUrl = vscode.workspace.isTrusted
      ? sanitizeDocsBaseUrl(
          config.get<string>("diagnostics.docsBaseUrl", DEFAULT_DOCS_BASE_URL)
        )
      : DEFAULT_DOCS_BASE_URL;

    const uriKey = doc.uri.toString();
    const startVersion = doc.version;
    cancelInFlight(uriKey);

    const controller = new AbortController();
    activeControllers.set(uriKey, controller);

    const args = [
      "check",
      "--json",
      "--timeout",
      String(timeoutSec),
      "--",
      "-",
    ];

    const child = spawn(exe, args, {
      shell: false,
      signal: controller.signal,
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
      env: {
        ...process.env,
        NoDefaultCurrentDirectoryInExePath: "1",
      },
    });

    const chunks: Buffer[] = [];
    let totalBytes = 0;

    child.stdin.on("error", () => {
      // Ignore EPIPE when child exits early or is aborted during rapid typing.
    });
    child.stdin.end(sourceText, "utf-8");

    child.stdout.on("data", (chunk: Buffer) => {
      totalBytes += chunk.length;
      if (totalBytes > MAX_STDOUT_BYTES) {
        controller.abort();
        return;
      }
      chunks.push(chunk);
    });

    child.on("error", () => {
      // Graceful degradation: keep TextMate syntax highlighting active even if thc is missing.
      if (activeControllers.get(uriKey) === controller) {
        activeControllers.delete(uriKey);
      }
    });

    child.on("close", () => {
      if (activeControllers.get(uriKey) !== controller) {
        return;
      }
      activeControllers.delete(uriKey);
      if (
        controller.signal.aborted ||
        doc.isClosed ||
        doc.version !== startVersion ||
        totalBytes === 0 ||
        totalBytes > MAX_STDOUT_BYTES
      ) {
        return;
      }
      try {
        const raw = Buffer.concat(chunks).toString("utf-8").trim();
        const payload = JSON.parse(raw) as CliCheckPayload;
        if (!Array.isArray(payload.diagnostics)) {
          return;
        }
        collection.set(doc.uri, toVsCodeDiagnostics(doc, payload.diagnostics, docsBaseUrl));
      } catch {
        // Ignore malformed output gracefully without crashing the extension host.
      }
    });
  }

  function scheduleDiagnostics(doc: vscode.TextDocument): void {
    if (!isSupportedThaiCodeDoc(doc)) {
      return;
    }
    const uriKey = doc.uri.toString();
    cancelInFlight(uriKey);
    const timer = setTimeout(() => {
      pendingTimers.delete(uriKey);
      runDiagnostics(doc);
    }, DEBOUNCE_MS);
    pendingTimers.set(uriKey, timer);
  }

  function refreshOpenThaiCodeDocs(): void {
    for (const doc of vscode.workspace.textDocuments) {
      if (!isSupportedThaiCodeDoc(doc)) {
        continue;
      }
      const cfg = vscode.workspace.getConfiguration("thaicode", doc.uri);
      if (!cfg.get<boolean>("diagnostics.enabled", true)) {
        cancelInFlight(doc.uri.toString());
        collection.delete(doc.uri);
      } else {
        scheduleDiagnostics(doc);
      }
    }
  }

  context.subscriptions.push(
    collection,
    vscode.workspace.onDidOpenTextDocument((doc) => scheduleDiagnostics(doc)),
    vscode.workspace.onDidChangeTextDocument((event) =>
      scheduleDiagnostics(event.document)
    ),
    vscode.workspace.onDidSaveTextDocument((doc) => scheduleDiagnostics(doc)),
    vscode.workspace.onDidCloseTextDocument((doc) => {
      const key = doc.uri.toString();
      cancelInFlight(key);
      collection.delete(doc.uri);
    }),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("thaicode")) {
        refreshOpenThaiCodeDocs();
      }
    }),
    vscode.workspace.onDidGrantWorkspaceTrust(() => {
      refreshOpenThaiCodeDocs();
    }),
    {
      dispose: () => {
        for (const key of Array.from(pendingTimers.keys())) {
          cancelInFlight(key);
        }
        for (const key of Array.from(activeControllers.keys())) {
          cancelInFlight(key);
        }
      },
    }
  );

  refreshOpenThaiCodeDocs();
  registerThaiCodeTestController(context, resolveThcExecutable);
  registerThaiCodeDebugAdapter(context, (uri) =>
    resolveThcExecutable(uri ?? vscode.Uri.file(process.cwd())) || "thc"
  );
  registerVirtualEnglishView(context, (uri) =>
    resolveThcExecutable(uri ?? vscode.Uri.file(process.cwd())) || "thc"
  );

  const rootCfg = vscode.workspace.getConfiguration("thaicode");
  if (rootCfg.get<boolean>("lsp.enabled", true) && vscode.workspace.isTrusted) {
    const lspExe =
      resolveThcExecutable(
        vscode.workspace.workspaceFolders?.[0]?.uri ?? vscode.Uri.file(process.cwd())
      ) || "thc";
    const lspClient = new ThaiCodeLspClient(lspExe, collection);
    lspClient.start();
    const inlayProvider: vscode.InlayHintsProvider = {
      onDidChangeInlayHints: lspClient.onDidRequestInlayHintRefresh,
      provideInlayHints: (doc, range) => lspClient.requestInlayHints(doc, range),
    };
    context.subscriptions.push(
      lspClient,
      vscode.languages.registerInlayHintsProvider({ language: "thaicode" }, inlayProvider),
      vscode.workspace.onDidOpenTextDocument((doc) => lspClient.didOpenDocument(doc)),
      vscode.workspace.onDidChangeTextDocument((ev) => lspClient.didChangeDocument(ev.document)),
      vscode.workspace.onDidCloseTextDocument((doc) => lspClient.didCloseDocument(doc)),
      vscode.workspace.onDidChangeConfiguration((ev) => {
        if (ev.affectsConfiguration("thaicode.bilingual.mode")) {
          const mode = vscode.workspace
            .getConfiguration("thaicode")
            .get<string>("bilingual.mode", "native");
          lspClient.updateBilingualMode(mode);
        }
      })
    );
  }
}

export function deactivate(): void {
  // All subscriptions and AbortControllers are cleaned up via context.subscriptions.
}
