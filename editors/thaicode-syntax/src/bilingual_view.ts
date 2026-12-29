/**
 * Read-Only Virtual English View (`thc-en://...`) for ThaiCode Bilingual Bridge (`E2`).
 * NEVER modifies the source `.thc` document; projects only the 94 fixed symbols into English.
 */
import { spawn } from "node:child_process";
import * as vscode from "vscode";

export const VIRTUAL_EN_SCHEME = "thc-en";

export class ThaiCodeVirtualEnglishProvider
  implements vscode.TextDocumentContentProvider, vscode.Disposable
{
  private readonly emitter = new vscode.EventEmitter<vscode.Uri>();
  public readonly onDidChange = this.emitter.event;

  constructor(private readonly resolveExe: (uri?: vscode.Uri) => string) {}

  public notifyChanged(sourceUri: vscode.Uri): void {
    this.emitter.fire(toVirtualEnglishUri(sourceUri));
  }

  public provideTextDocumentContent(
    uri: vscode.Uri,
    token: vscode.CancellationToken
  ): Promise<string> {
    const sourceUri = fromVirtualEnglishUri(uri);
    const openDoc = vscode.workspace.textDocuments.find(
      (d) => d.uri.toString() === sourceUri.toString()
    );
    const sourceText = openDoc ? openDoc.getText() : "";
    if (!sourceText) {
      return Promise.resolve("// [ThaiCode Virtual English View] เปิดไฟล์ .thc ต้นฉบับก่อนดูมุมมองนี้\n");
    }

    const exe = this.resolveExe(sourceUri);
    return new Promise((resolve) => {
      const child = spawn(exe, ["ast", "--format=virtual-en", "--", "-"], {
        shell: false,
        windowsHide: true,
        stdio: ["pipe", "pipe", "ignore"],
      });

      const chunks: Buffer[] = [];
      let done = false;
      const finish = (text: string) => {
        if (!done) {
          done = true;
          resolve(text);
        }
      };

      token.onCancellationRequested(() => {
        child.kill();
        finish("// Cancelled\n");
      });

      child.stdout.on("data", (buf: Buffer) => chunks.push(buf));
      child.on("error", () => finish(`// [thc unavailable]\n${sourceText}`));
      child.on("close", (code) => {
        if (code === 0 && chunks.length > 0) {
          const header =
            "// [ThaiCode Virtual English View — Read-Only; source .thc is NOT modified]\n";
          finish(header + Buffer.concat(chunks).toString("utf8"));
        } else {
          finish(sourceText);
        }
      });
      child.stdin.on("error", () => {
        // Ignore EPIPE
      });
      child.stdin.end(sourceText, "utf8");
    });
  }

  public dispose(): void {
    this.emitter.dispose();
  }
}

export function toVirtualEnglishUri(sourceUri: vscode.Uri): vscode.Uri {
  const encoded = Buffer.from(sourceUri.toString(), "utf8").toString("base64url");
  return vscode.Uri.parse(`${VIRTUAL_EN_SCHEME}:///view/${encoded}.thc`);
}

export function fromVirtualEnglishUri(virtualUri: vscode.Uri): vscode.Uri {
  const base = virtualUri.path.replace(/^\/view\//, "").replace(/\.thc$/, "");
  try {
    const decoded = Buffer.from(base, "base64url").toString("utf8");
    return vscode.Uri.parse(decoded);
  } catch {
    return virtualUri;
  }
}

export function registerVirtualEnglishView(
  context: vscode.ExtensionContext,
  resolveExe: (uri?: vscode.Uri) => string
): ThaiCodeVirtualEnglishProvider {
  const provider = new ThaiCodeVirtualEnglishProvider(resolveExe);
  context.subscriptions.push(
    provider,
    vscode.workspace.registerTextDocumentContentProvider(VIRTUAL_EN_SCHEME, provider),
    vscode.commands.registerCommand("thaicode.openVirtualEnglishView", async () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor || editor.document.languageId !== "thaicode") {
        void vscode.window.showInformationMessage("กรุณาเปิดไฟล์ .thc ก่อนเปิดมุมมอง Virtual English");
        return;
      }
      const vUri = toVirtualEnglishUri(editor.document.uri);
      const doc = await vscode.workspace.openTextDocument(vUri);
      await vscode.window.showTextDocument(doc, {
        viewColumn: vscode.ViewColumn.Beside,
        preview: true,
        preserveFocus: true,
      });
    }),
    vscode.workspace.onDidChangeTextDocument((e) => {
      if (e.document.languageId === "thaicode" && e.document.uri.scheme !== VIRTUAL_EN_SCHEME) {
        provider.notifyChanged(e.document.uri);
      }
    })
  );
  return provider;
}
