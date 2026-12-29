#!/usr/bin/env node
// Node.js Conformance & 100-Run UTF-8 Stress Verifier for ThaiCode v2.1.1 `tc-wasm`.
// Runs all 52 cases in `conformance/manifest.json` against the compiled `.wasm` binary
// (built outside sync folder in `build-v2.1.1/wasm-staging/pkg-node/`).

import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, "..");

const BUILD_ROOT =
  process.env.THAICODE_BUILD_ROOT ||
  path.resolve(REPO_ROOT, "..", "..", "noppadon-chaiwisut-backups", "build-v2.1.1");
const PKG_NODE = path.join(BUILD_ROOT, "wasm-staging", "pkg-node", "tc_wasm.js");

if (!fs.existsSync(PKG_NODE)) {
  console.error(`[run_wasm_conformance] Missing WASM pkg-node at ${PKG_NODE}. Run scripts/build_wasm_web.py first.`);
  process.exit(71);
}

const wasm = require(PKG_NODE);

function normNewlines(s) {
  return String(s ?? "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

function runConformance52() {
  const manifestPath = path.join(REPO_ROOT, "conformance", "manifest.json");
  const casesDir = path.join(REPO_ROOT, "conformance", "cases");
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));

  let passed = 0;
  const failures = [];

  for (const c of manifest.cases) {
    const entryRel = c.entry;
    const filesHex = {};
    let entrySource = "";
    let entryName = c.entry_dest || path.basename(entryRel);

    for (const f of c.files) {
      const fullPath = path.join(casesDir, f.path);
      const rawBuf = fs.readFileSync(fullPath);
      const dest = (f.dest || path.basename(f.path)).replace(/\\/g, "/");
      if (f.path === entryRel) {
        entrySource = rawBuf.toString("utf-8");
        entryName = dest;
      }
      filesHex[dest] = rawBuf.toString("hex");
    }

    let payload;
    if (c.mode === "check") {
      payload = JSON.parse(wasm.check_source_json(entrySource));
    } else {
      const opts = JSON.stringify({
        filename: entryName,
        files_hex: filesHex,
      });
      payload = JSON.parse(wasm.run_source_json(entrySource, opts));
    }

    let ok = true;
    const reasons = [];

    if (payload.exit_code !== c.expected_exit_code) {
      ok = false;
      reasons.push(`exit_code mismatch (expected ${c.expected_exit_code}, got ${payload.exit_code}, diags=${JSON.stringify(payload.diagnostics)})`);
    }
    if (typeof c.expected_stdout === "string") {
      const gotOut = normNewlines(payload.stdout);
      const expOut = normNewlines(c.expected_stdout);
      if (gotOut !== expOut) {
        ok = false;
        reasons.push(`stdout mismatch (expected ${JSON.stringify(expOut)}, got ${JSON.stringify(gotOut)})`);
      }
    }
    if (c.expected_code) {
      const first = (payload.diagnostics && payload.diagnostics[0]) || {};
      if (first.code !== c.expected_code) {
        ok = false;
        reasons.push(`error code mismatch (expected ${c.expected_code}, got ${first.code})`);
      }
      if (c.expected_stage && first.stage !== c.expected_stage) {
        ok = false;
        reasons.push(`stage mismatch (expected ${c.expected_stage}, got ${first.stage})`);
      }
    }

    if (ok) {
      passed += 1;
    } else {
      failures.push(`${c.id}: ${reasons.join("; ")}`);
    }
  }

  return { total: manifest.cases.length, passed, failed: failures.length, failures };
}

function runStress100AndUtf8Chunking() {
  const thaiEmojiLine = "สวัสดีไทยโค้ด🇹🇭🚀🎉ก๋วยเตี๋ยวต้มยำน้ำข้น";
  const src = `ให้ ข = ""\nสำหรับ ค = 1 ถึง 120\n    ข = ข + "${thaiEmojiLine}"\nจบ\nแสดง(ขนาด(ข), ข)\n`;
  let fffdCount = 0;
  let detachedErrors = 0;

  for (let i = 0; i < 100; i += 1) {
    try {
      const res = JSON.parse(wasm.run_source_json(src, "{}"));
      if (!res.ok || res.exit_code !== 0) {
        throw new Error(`Run ${i} failed: ${JSON.stringify(res.diagnostics)}`);
      }
      if (res.stdout.includes("\uFFFD")) {
        fffdCount += 1;
      }
      if (!res.stdout.includes(thaiEmojiLine)) {
        throw new Error(`Run ${i} lost Thai/Emoji payload`);
      }
    } catch (err) {
      detachedErrors += 1;
      console.error(`Stress run ${i} error:`, err);
    }
  }
  return { runs: 100, fffdCount, detachedErrors };
}

const info = JSON.parse(wasm.engine_info_json());
const conf = runConformance52();
const stress = runStress100AndUtf8Chunking();

const report = {
  ok: conf.failed === 0 && stress.fffdCount === 0 && stress.detachedErrors === 0,
  engine_info: info,
  conformance: conf,
  stress_100_runs: stress,
};
console.log(JSON.stringify(report, null, 2));
if (!report.ok) {
  process.exit(1);
}
