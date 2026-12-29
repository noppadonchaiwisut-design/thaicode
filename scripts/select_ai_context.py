"""Deterministic Zero-Dependency AI Context Selector (``context_index.json`` <= 10,000 UTF-8 bytes).

Implements the Playbook 03 §2 selection pipeline without Vector RAG:
1. ``normalize_match_key(text)``: strips ``U+200B..200D`` / ``U+FEFF`` -> NFKC +
   decomposes ``U+0E33`` -> ``U+0E4D + U+0E32`` -> collapses ``เเ`` -> ``แ`` -> ``casefold()``.
2. 5-tier deterministic scoring: ``exact_keys`` (10) > ``error_codes`` (8) >
   ``option_keys`` (6) > ``intent_tags`` (4) > ``synonyms`` (3).
3. BFS graph expansion on ``requires`` (never drops ``sig`` of required cards).
4. Enforces hard cap ``10,000`` UTF-8 bytes (raises ``BudgetOverflowError`` if exceeded).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
from collections import deque
from pathlib import Path
from typing import Any

MAX_CONTEXT_BYTES: int = 10_000
SOFT_CAP_BYTES: int = 9_400

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX_PATH = REPO_ROOT / "docs" / "ai" / "context_index.json"

_ZERO_WIDTH_STRIP = str.maketrans("", "", "\u200b\u200c\u200d\ufeff")


class BudgetOverflowError(RuntimeError):
    """Raised when required context cards exceed the 10,000 UTF-8 byte ceiling."""


def normalize_match_key(text: str) -> str:
    """Normalize Thai/ASCII query or index keys deterministically."""
    cleaned = text.translate(_ZERO_WIDTH_STRIP)
    nfkc = unicodedata.normalize("NFKC", cleaned)
    decomposed = nfkc.replace("\u0e33", "\u0e4d\u0e32")
    collapsed = decomposed.replace("\u0e40\u0e40", "\u0e41")
    return collapsed.casefold().strip()


def utf8_byte_len(text: str) -> int:
    return len(text.encode("utf-8"))


def sha256_8(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def select_context(
    query: str,
    index_data: dict[str, Any],
    *,
    soft_cap_bytes: int = SOFT_CAP_BYTES,
    hard_cap_bytes: int = MAX_CONTEXT_BYTES,
) -> dict[str, Any]:
    """Select ranked cards plus BFS ``requires`` strictly under ``hard_cap_bytes``."""
    cards: list[dict[str, Any]] = index_data.get("cards", [])
    by_id: dict[str, dict[str, Any]] = {c["id"]: c for c in cards}
    q_norm = normalize_match_key(query)

    scored: list[tuple[int, str, dict[str, Any]]] = []
    for card in cards:
        score = 0
        for key in card.get("exact_keys", ()):
            kn = normalize_match_key(key)
            if kn and kn in q_norm:
                score += 10
        for code in card.get("error_codes", ()):
            cn = normalize_match_key(code)
            if cn and cn in q_norm:
                score += 8
        for opt in card.get("option_keys", ()):
            on = normalize_match_key(opt)
            if on and on in q_norm:
                score += 6
        for tag in card.get("intent_tags", ()):
            tn = normalize_match_key(tag)
            if tn and tn in q_norm:
                score += 4
        for syn in card.get("synonyms", ()):
            sn = normalize_match_key(syn)
            if sn and sn in q_norm:
                score += 3
        if score > 0:
            scored.append((score, card["id"], card))

    scored.sort(key=lambda item: (-item[0], item[1]))
    selected_ids: list[str] = []
    required_ids: set[str] = set()

    # BFS expand requires from matched cards (or default core catalog on 0 matches)
    queue: deque[str] = deque()
    if scored:
        for _s, cid, _c in scored[:8]:
            if cid not in required_ids:
                selected_ids.append(cid)
                queue.append(cid)
    else:
        for cid in index_data.get("default_core_ids", ()):
            if cid in by_id:
                selected_ids.append(cid)
                queue.append(cid)

    while queue:
        cid = queue.popleft()
        card = by_id.get(cid)
        if not card:
            continue
        for req_id in card.get("requires", ()):
            if req_id in by_id and req_id not in required_ids:
                required_ids.add(req_id)
                if req_id not in selected_ids:
                    selected_ids.append(req_id)
                queue.append(req_id)

    rendered_parts: list[str] = []
    used_bytes = 0
    kept_ids: list[str] = []
    for cid in selected_ids:
        card = by_id[cid]
        sig = str(card.get("sig", "")).strip()
        if not sig:
            continue
        block = f"- [{cid}] {card.get('symbol_th_nfc', '')}: {sig}\n"
        blen = utf8_byte_len(block)
        if used_bytes + blen > soft_cap_bytes and cid not in required_ids:
            continue
        if used_bytes + blen > hard_cap_bytes:
            raise BudgetOverflowError(
                f"Required context exceeds {hard_cap_bytes} UTF-8 bytes ({used_bytes + blen} B)"
            )
        rendered_parts.append(block)
        kept_ids.append(cid)
        used_bytes += blen

    text = "".join(rendered_parts)
    return {
        "ok": True,
        "unit": "utf8_bytes",
        "utf8_bytes": utf8_byte_len(text),
        "soft_cap_bytes": soft_cap_bytes,
        "hard_cap_bytes": hard_cap_bytes,
        "selected_ids": kept_ids,
        "context": text,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v1.1.0 Deterministic AI Context Selector")
    parser.add_argument("query", help="Thai or ASCII task query")
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX_PATH)
    args = parser.parse_args(argv)
    index_data = json.loads(args.index.read_text(encoding="utf-8"))
    result = select_context(args.query, index_data)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
