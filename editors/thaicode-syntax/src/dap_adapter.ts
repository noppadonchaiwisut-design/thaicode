/**
 * Separate-Process DAP Adapter Factory for ThaiCode v2.0.0 (`thc dap`).
 * Strictly launches `thc dap` as an isolated debug adapter executable (NEVER multiplexed with LSP).
 */
import * as vscode from "vscode";

export class ThaiCodeDebugAdapterFactory implements vscode.DebugAdapterDescriptorFactory {
  constructor(private readonly resolveExe: (uri: vscode.Uri | undefined) => string) {}

  public createDebugAdapterDescriptor(
    session: vscode.DebugSession
  ): vscode.ProviderResult<vscode.DebugAdapterDescriptor> {
    if (!vscode.workspace.isTrusted) {
      throw new Error(
        "ไม่อนุญาตให้เริ่มดีบักเกอร์ (thc dap) ในพื้นที่ทำงานที่ยังไม่น่าเชื่อถือ (Workspace Trust)"
      );
    }
    const folderUri = session.workspaceFolder?.uri;
    const exe = this.resolveExe(folderUri);
    return new vscode.DebugAdapterExecutable(exe, ["dap"]);
  }
}

export function registerThaiCodeDebugAdapter(
  context: vscode.ExtensionContext,
  resolveExe: (uri: vscode.Uri | undefined) => string
): void {
  const factory = new ThaiCodeDebugAdapterFactory(resolveExe);
  context.subscriptions.push(
    vscode.debug.registerDebugAdapterDescriptorFactory("thaicode", factory)
  );
}
