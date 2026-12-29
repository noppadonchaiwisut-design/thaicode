import { spawn } from "node:child_process";
import * as path from "node:path";
import { StringDecoder } from "node:string_decoder";
import * as vscode from "vscode";

interface NdjsonTestEvent {
  schema?: string;
  event?: string;
  test_id?: string;
  file?: string;
  name?: string;
  status?: string;
  duration_ms?: number;
  reason?: string;
  code?: string;
  message?: string;
  diff?: {
    actual?: unknown;
    expected?: unknown;
  };
  text?: string;
  exit_code?: number;
}

const TEST_DECL_RE = /(?<![\u0E01-\u0E5BA-Za-z0-9_])ทดสอบ(?:\.(?:ข้ามข้อ|ข้ามทดสอบ|เฉพาะ))?\(\s*(["'])((?:\\.|(?!\1).)+)\1/g;

function stripLineCommentOutsideStrings(line: string): string {
  let quote: string | null = null;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote !== null) {
      if (ch === "\\") {
        i += 1;
        continue;
      }
      if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === "/" && i + 1 < line.length && line[i + 1] === "/") {
      return line.slice(0, i);
    }
  }
  return line;
}

export function isThaiCodeTestFile(uri: vscode.Uri): boolean {
  if (uri.scheme !== "file") {
    return false;
  }
  const base = path.basename(uri.fsPath);
  if (!base.endsWith(".thc")) {
    return false;
  }
  const stem = base.slice(0, -4);
  return (
    stem.endsWith("_test") ||
    stem.startsWith("test_") ||
    stem.endsWith("_ทดสอบ") ||
    stem.startsWith("ทดสอบ_")
  );
}

/**
 * Register VS Code Test Explorer controller for `thc test --json` (thaicode.test.v1).
 *
 * Implements DR-V120-02 & DR-V120-06 contracts:
 * - Lazy discovery (`onDidOpenTextDocument` + `canResolveChildren = true` + `resolveHandler`)
 * - Unique stable `test_id` per test item
 * - `StringDecoder("utf8")` to prevent split multi-byte Thai UTF-8 chunks
 * - Converts `\n` -> `\r\n` for `testRun.appendOutput(...)`
 * - Attaches `expectedOutput`, `actualOutput`, and `stackTrace` to `vscode.TestMessage`
 */
export function registerThaiCodeTestController(
  context: vscode.ExtensionContext,
  resolveThcExecutable: (resourceUri: vscode.Uri) => string | null
): vscode.TestController {
  const controller = vscode.tests.createTestController(
    "thaicode-tests",
    "ไทยโค้ด (ThaiCode Tests)"
  );

  function getOrCreateFileItem(uri: vscode.Uri): vscode.TestItem {
    const fileId = uri.toString();
    const existing = controller.items.get(fileId);
    if (existing) {
      return existing;
    }
    const item = controller.createTestItem(fileId, path.basename(uri.fsPath), uri);
    item.canResolveChildren = true;
    controller.items.add(item);
    return item;
  }

  async function discoverTestsInDocument(doc: vscode.TextDocument): Promise<void> {
    if (!isThaiCodeTestFile(doc.uri)) {
      return;
    }
    const fileItem = getOrCreateFileItem(doc.uri);
    const seen = new Set<string>();
    const text = doc.getText();
    const lines = text.split(/\r\n|\n|\r/);
    const childIds = new Set<string>();

    for (let lineIdx = 0; lineIdx < lines.length; lineIdx += 1) {
      // Strip // comments outside string literals (preserves URLs like https://... in test names)
      const lineText = stripLineCommentOutsideStrings(lines[lineIdx]);
      TEST_DECL_RE.lastIndex = 0;
      let match: RegExpExecArray | null;
      while ((match = TEST_DECL_RE.exec(lineText)) !== null) {
        const testName = match[2].normalize("NFC");
        const normPath = doc.uri.fsPath.replace(/\\/g, "/");
        const testId = `${normPath}::${testName}`;
        if (seen.has(testId)) {
          continue;
        }
        seen.add(testId);
        childIds.add(testId);
        const child = controller.createTestItem(testId, testName, doc.uri);
        child.range = new vscode.Range(lineIdx, match.index, lineIdx, match.index + match[0].length);
        fileItem.children.add(child);
      }
    }

    fileItem.children.forEach((child) => {
      if (!childIds.has(child.id)) {
        fileItem.children.delete(child.id);
      }
    });
  }

  controller.resolveHandler = async (item?: vscode.TestItem): Promise<void> => {
    if (!item) {
      const uris = await vscode.workspace.findFiles(
        "**/{*_test,test_*,*_ทดสอบ,ทดสอบ_*}.thc",
        "**/node_modules/**"
      );
      for (const uri of uris) {
        getOrCreateFileItem(uri);
      }
      return;
    }
    if (item.uri) {
      const doc = await vscode.workspace.openTextDocument(item.uri);
      await discoverTestsInDocument(doc);
    }
  };

  async function runHandler(
    request: vscode.TestRunRequest,
    token: vscode.CancellationToken
  ): Promise<void> {
    const run = controller.createTestRun(request);
    const targetItems: vscode.TestItem[] = [];

    if (request.include && request.include.length > 0) {
      for (const item of request.include) {
        targetItems.push(item);
      }
    } else {
      controller.items.forEach((item) => targetItems.push(item));
    }

    const fileMap = new Map<string, vscode.TestItem>();
    const caseMap = new Map<string, vscode.TestItem>();
    const fileFilterNames = new Map<string, Set<string>>();
    const wholeFileSet = new Set<string>();

    for (const item of targetItems) {
      if (!item.uri) {
        continue;
      }
      run.enqueued(item);
      const normPath = item.uri.fsPath.replace(/\\/g, "/");
      if (item.id === item.uri.toString()) {
        wholeFileSet.add(normPath);
        fileMap.set(normPath, item);
        item.children.forEach((child) => {
          run.enqueued(child);
          caseMap.set(child.id, child);
        });
      } else {
        caseMap.set(item.id, item);
        fileMap.set(normPath, item.parent || item);
        if (!fileFilterNames.has(normPath)) {
          fileFilterNames.set(normPath, new Set<string>());
        }
        fileFilterNames.get(normPath)!.add(item.label);
      }
    }

    for (const [normPath, fileItem] of fileMap.entries()) {
      if (token.isCancellationRequested) {
        break;
      }
      if (!fileItem.uri) {
        continue;
      }
      const exe = resolveThcExecutable(fileItem.uri);
      if (!exe) {
        run.errored(fileItem, new vscode.TestMessage("ไม่พบคำสั่ง thc สำหรับรันเทสต์"));
        continue;
      }

      const isFiltered = !wholeFileSet.has(normPath);
      const filterNames = isFiltered ? Array.from(fileFilterNames.get(normPath) || []) : [];

      await new Promise<void>((resolve) => {
        const args = ["test", "--json", "--isolate=eval"];
        if (isFiltered && filterNames.length === 1) {
          args.push("--filter", filterNames[0]);
        }
        args.push("--", fileItem.uri!.fsPath);
        const child = spawn(exe, args, {
          shell: false,
          windowsHide: true,
          stdio: ["ignore", "pipe", "ignore"],
          env: {
            ...process.env,
            NoDefaultCurrentDirectoryInExePath: "1",
          },
        });

        const cancelSub = token.onCancellationRequested(() => {
          child.kill();
        });

        // Decode UTF-8 stream safely across arbitrary Buffer chunk boundaries
        const decoder = new StringDecoder("utf8");
        let pendingLine = "";

        const processLine = (line: string): void => {
          const trimmed = line.trim();
          if (!trimmed) {
            return;
          }
          let ev: NdjsonTestEvent;
          try {
            ev = JSON.parse(trimmed) as NdjsonTestEvent;
          } catch {
            return;
          }
          if (ev.schema !== "thaicode.test.v1") {
            return;
          }

          const matchedCase = ev.test_id ? caseMap.get(ev.test_id) : undefined;
          if (isFiltered && ev.test_id && !matchedCase && ev.event !== "compile_error") {
            return;
          }
          const target = matchedCase || fileItem;
          switch (ev.event) {
            case "test_start":
              run.started(target);
              break;
            case "output":
              if (ev.text) {
                run.appendOutput(ev.text.replace(/\r?\n/g, "\r\n"), undefined, target);
              }
              break;
            case "pass":
              run.passed(target, ev.duration_ms);
              break;
            case "skip":
              run.skipped(target);
              break;
            case "fail":
            case "compile_error": {
              const msg = new vscode.TestMessage(ev.message || "การทดสอบไม่ผ่าน");
              if (ev.diff && ev.diff.expected !== undefined) {
                msg.expectedOutput = JSON.stringify(ev.diff.expected, null, 2);
              }
              if (ev.diff && ev.diff.actual !== undefined) {
                msg.actualOutput = JSON.stringify(ev.diff.actual, null, 2);
              }
              if (fileItem.uri) {
                msg.stackTrace = [
                  new vscode.TestMessageStackFrame(
                    `${ev.code || "E652"}: ${ev.name || normPath}`,
                    fileItem.uri,
                    target.range?.start
                  ),
                ];
              }
              if (ev.event === "compile_error") {
                run.errored(target, msg, ev.duration_ms);
              } else {
                run.failed(target, msg, ev.duration_ms);
              }
              break;
            }
            default:
              break;
          }
        };

        child.stdout.on("data", (chunk: Buffer) => {
          pendingLine += decoder.write(chunk);
          let nl = pendingLine.indexOf("\n");
          while (nl !== -1) {
            const line = pendingLine.slice(0, nl);
            pendingLine = pendingLine.slice(nl + 1);
            processLine(line);
            nl = pendingLine.indexOf("\n");
          }
        });

        child.on("close", () => {
          pendingLine += decoder.end();
          if (pendingLine.trim()) {
            processLine(pendingLine);
          }
          cancelSub.dispose();
          resolve();
        });

        child.on("error", (err) => {
          run.errored(fileItem, new vscode.TestMessage(`ไม่สามารถเรียก thc test ได้: ${err.message}`));
          cancelSub.dispose();
          resolve();
        });
      });
    }

    run.end();
  }

  controller.createRunProfile(
    "รันเทสต์ไทยโค้ด (thc test)",
    vscode.TestRunProfileKind.Run,
    runHandler,
    true
  );

  context.subscriptions.push(
    controller,
    vscode.workspace.onDidOpenTextDocument((doc) => {
      void discoverTestsInDocument(doc);
    }),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      void discoverTestsInDocument(doc);
    })
  );

  for (const doc of vscode.workspace.textDocuments) {
    if (isThaiCodeTestFile(doc.uri)) {
      void discoverTestsInDocument(doc);
    }
  }

  return controller;
}
