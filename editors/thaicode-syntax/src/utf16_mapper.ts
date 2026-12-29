/**
 * Pure UTF-16 coordinate mapper for ThaiCode CLI Contract v1.0 diagnostics.
 *
 * VS Code positions use 0-based UTF-16 code units, while ThaiCode ``span.col``
 * and ``span.end_col`` are 1-based Unicode scalar (code point) columns.
 * NEVER use ``span.display_col`` directly as a VS Code character offset.
 */

const THAI_MN_REGEX = /[\u0E31\u0E34-\u0E3A\u0E47-\u0E4E\u0300-\u036F]/;

export interface Utf16Range {
  start: number;
  end: number;
}

/**
 * Convert a 1-based Unicode scalar (code point) column into a 0-based UTF-16
 * code unit offset within ``lineText``, safely clamped to ``[0, lineText.length]``.
 */
export function codePointColToUtf16Offset(lineText: string, col1Based: number): number {
  const targetCpIndex = Math.max(0, Math.floor(col1Based) - 1);
  let cpIndex = 0;
  let utf16Offset = 0;

  while (utf16Offset < lineText.length && cpIndex < targetCpIndex) {
    const cp = lineText.codePointAt(utf16Offset);
    if (cp === undefined) {
      break;
    }
    utf16Offset += cp > 0xffff ? 2 : 1;
    cpIndex += 1;
  }

  return Math.min(utf16Offset, lineText.length);
}

/**
 * Ensure squiggle ranges on Thai combining marks (Mn) or empty spans expand
 * cleanly across the base consonant + trailing combining marks so VS Code
 * renders a clearly visible underline.
 */
export function expandZeroWidthSpanForThai(
  lineText: string,
  startUtf16: number,
  endUtf16: number
): Utf16Range {
  const len = lineText.length;
  let start = Math.max(0, Math.min(startUtf16, len));
  let end = Math.max(start, Math.min(endUtf16, len));

  // If the span begins on one or more combining marks (e.g. stacked vowel + tone mark),
  // step back across all leading marks to include the base character.
  while (start > 0 && start < len && THAI_MN_REGEX.test(lineText[start])) {
    start -= 1;
  }

  // Never leave `start` pointing to a low UTF-16 surrogate; include its high surrogate.
  if (start > 0 && start < len) {
    const cu = lineText.charCodeAt(start);
    const prev = lineText.charCodeAt(start - 1);
    if (cu >= 0xdc00 && cu <= 0xdfff && prev >= 0xd800 && prev <= 0xdbff) {
      start -= 1;
    }
  }

  // Never leave `end` splitting a UTF-16 surrogate pair.
  if (end > 0 && end < len) {
    const cu = lineText.charCodeAt(end);
    const prev = lineText.charCodeAt(end - 1);
    if (cu >= 0xdc00 && cu <= 0xdfff && prev >= 0xd800 && prev <= 0xdbff) {
      end += 1;
    }
  }

  // If zero-width, advance at least one full Unicode scalar when possible.
  if (end === start && end < len) {
    const cp = lineText.codePointAt(end);
    end += cp !== undefined && cp > 0xffff ? 2 : 1;
  }

  // Include any trailing combining marks attached to the last base character.
  while (end < len && THAI_MN_REGEX.test(lineText[end])) {
    end += 1;
  }

  return { start, end };
}

export const DEFAULT_DOCS_BASE_URL = "https://thaicode.pages.dev/reference/errors/";

/**
 * Validate documentation base URL against an explicit safe-scheme allowlist
 * (``https:``, or ``http://localhost`` / ``http://127.0.0.1`` for local dev).
 * Falls back to ``DEFAULT_DOCS_BASE_URL`` for any untrusted or arbitrary URI scheme.
 */
export function sanitizeDocsBaseUrl(baseUrl: string): string {
  const trimmed = (baseUrl || "").trim();
  if (!trimmed) {
    return DEFAULT_DOCS_BASE_URL;
  }
  try {
    const parsed = new URL(trimmed);
    const isHttps = parsed.protocol === "https:";
    const isLocalHttp =
      parsed.protocol === "http:" &&
      (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1");
    if (!isHttps && !isLocalHttp) {
      return DEFAULT_DOCS_BASE_URL;
    }
    return parsed.href;
  } catch {
    return DEFAULT_DOCS_BASE_URL;
  }
}

/**
 * Construct the anchored documentation URL for an E101-E507 error code.
 */
export function buildErrorDocUrl(baseUrl: string, code: string): string {
  const safeBase = sanitizeDocsBaseUrl(baseUrl);
  const cleanBase = safeBase.endsWith("/") ? safeBase : `${safeBase}/`;
  const cleanCode = code.trim().toLowerCase();
  if (/^e\d{3}$/.test(cleanCode)) {
    return `${cleanBase}#${cleanCode}`;
  }
  return cleanBase;
}
