"""Core v1.1.0 runtime types: ``ThaiBytes``, ``ThaiBytesBuilder``, ``ThaiUtf8StreamDecoder``, ``ThaiResource``, and ``ResourceArena``.

Zero-Dependency implementation conforming to ``docs/specs/02-thaicode-language-spec-v1.1.md``:
- ``ThaiBytes``: immutable octet sequence, O(1) length, ``ThaiDict`` hashable key,
  strict ``type(x) is int`` (``0..255``), rejects ``str``/``list`` equality.
- ``ThaiBytesBuilder``: write-once builder transitioning to ``CONSUMED`` on ``seal()`` (``E516``).
- ``ThaiUtf8StreamDecoder``: incremental UTF-8 decoder retaining 1–3 trailing bytes across chunks.
- ``ThaiResource``: 5-state lifecycle (``OPEN``, ``IN_USE``, ``CLOSING``, ``CLOSED``, ``POISONED``),
  ``__slots__`` + ``__weakref__``, ``__hash__ = None`` (unhashable in ``ThaiDict``).
- ``ResourceArena``: deterministic priority-LIFO cleanup (Workers 10 -> Cursors 20 -> DB 30 ->
  Client 40 -> Listener 50 -> Files 60).
"""

from __future__ import annotations

import base64
import binascii
import codecs
import itertools
import threading
from collections.abc import Callable
from enum import Enum
from typing import Any

from thaicode.diagnostics import LangError, make_e5xx
from thaicode.tokens import SourceSpan

MAX_BYTES_LENGTH: int = 16_777_216  # 16 MiB

_FALLBACK_SPAN = SourceSpan(0, 0, 1, 1, 1, 1, 1)
_HANDLE_ID_COUNTER = itertools.count(1)
_HANDLE_ID_LOCK = threading.Lock()


def next_handle_id() -> int:
    """Return a strictly increasing uint64-safe handle identifier."""
    with _HANDLE_ID_LOCK:
        return next(_HANDLE_ID_COUNTER)


class ResourceState(Enum):
    """5-state lifecycle for ``ThaiResource`` handles."""

    OPEN = "OPEN"
    IN_USE = "IN_USE"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    POISONED = "POISONED"


# Priority levels for deterministic Arena LIFO closing (lower number closes FIRST).
PRIORITY_WORKER: int = 10
PRIORITY_CURSOR: int = 20
PRIORITY_DB: int = 30
PRIORITY_CLIENT: int = 40
PRIORITY_LISTENER: int = 50
PRIORITY_FILE: int = 60


class ThaiBytes:
    """Immutable byte sequence (``ไบต์``) with O(1) length and strict UTF-8 boundaries."""

    __slots__ = ("_data",)

    def __init__(self, data: bytes) -> None:
        if not isinstance(data, bytes):
            data = bytes(data)
        self._data: bytes = data

    @property
    def raw(self) -> bytes:
        return self._data

    def __len__(self) -> int:
        return len(self._data)

    def __hash__(self) -> int:
        return hash((ThaiBytes, self._data))

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ThaiBytes):
            return self._data == other._data
        return False

    def __repr__(self) -> str:
        return f"<ไบต์ {len(self._data)} ไบต์>"

    def __str__(self) -> str:
        return self.__repr__()

    @classmethod
    def from_utf8(cls, text: str, *, span: SourceSpan = _FALLBACK_SPAN, max_bytes: int = MAX_BYTES_LENGTH) -> ThaiBytes:
        try:
            encoded = text.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise make_e5xx(
                "E510",
                reason_th=f"ไม่สามารถเข้ารหัสข้อความเป็น UTF-8 ได้ ({exc.reason})",
                reason_key="utf8_encode_error",
                span=span,
            ) from None
        if len(encoded) > max_bytes:
            raise make_e5xx(
                "E514",
                reason_th=f"ขนาด {len(encoded)} ไบต์ เกินเพดาน {max_bytes} ไบต์",
                reason_key="bytes_limit_exceeded",
                span=span,
            )
        return cls(encoded)

    def to_utf8(self, *, span: SourceSpan = _FALLBACK_SPAN) -> str:
        try:
            return self._data.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise make_e5xx(
                "E510",
                reason_th=f"ไบต์ไม่ถูกต้องตามรูปแบบ UTF-8 ที่ตำแหน่ง {exc.start}",
                reason_key="utf8_decode_error",
                span=span,
            ) from None

    @classmethod
    def from_int_list(
        cls,
        items: list[Any],
        *,
        span: SourceSpan = _FALLBACK_SPAN,
        max_bytes: int = MAX_BYTES_LENGTH,
    ) -> ThaiBytes:
        if len(items) > max_bytes:
            raise make_e5xx(
                "E514",
                reason_th=f"ขนาด {len(items)} ไบต์ เกินเพดาน {max_bytes} ไบต์",
                reason_key="bytes_limit_exceeded",
                span=span,
            )
        buf = bytearray(len(items))
        for idx, item in enumerate(items):
            if type(item) is not int:
                raise make_e5xx(
                    "E512",
                    reason_th=f"สมาชิกตำแหน่งที่ {idx} ต้องเป็นจำนวนเต็ม 0–255 (ห้ามใช้ตรรกะหรือชนิดอื่น)",
                    reason_key="byte_element_not_strict_int",
                    span=span,
                )
            if item < 0 or item > 255:
                raise make_e5xx(
                    "E512",
                    reason_th=f"ค่าไบต์ตำแหน่งที่ {idx} ({item}) อยู่นอกช่วง 0–255",
                    reason_key="byte_element_out_of_range",
                    span=span,
                )
            buf[idx] = item
        return cls(bytes(buf))

    def to_int_list(self) -> list[int]:
        return list(self._data)

    def to_hex(self) -> str:
        return self._data.hex()

    @classmethod
    def from_hex(cls, hex_text: str, *, span: SourceSpan = _FALLBACK_SPAN, max_bytes: int = MAX_BYTES_LENGTH) -> ThaiBytes:
        cleaned = hex_text.strip()
        try:
            raw = bytes.fromhex(cleaned)
        except ValueError as exc:
            raise make_e5xx(
                "E511",
                reason_th=f"รูปแบบฐานสิบหก (hex) ไม่ถูกต้อง: {exc}",
                reason_key="invalid_hex",
                span=span,
            ) from None
        if len(raw) > max_bytes:
            raise make_e5xx(
                "E514",
                reason_th=f"ขนาด {len(raw)} ไบต์ เกินเพดาน {max_bytes} ไบต์",
                reason_key="bytes_limit_exceeded",
                span=span,
            )
        return cls(raw)

    def to_base64(self, *, urlsafe: bool = False) -> str:
        fn = base64.urlsafe_b64encode if urlsafe else base64.b64encode
        return fn(self._data).decode("ascii")

    @classmethod
    def from_base64(
        cls,
        b64_text: str,
        *,
        urlsafe: bool = False,
        span: SourceSpan = _FALLBACK_SPAN,
        max_bytes: int = MAX_BYTES_LENGTH,
    ) -> ThaiBytes:
        try:
            raw_ascii = b64_text.strip().encode("ascii", errors="strict")
        except UnicodeEncodeError:
            raise make_e5xx(
                "E511",
                reason_th="ข้อความ base64 ต้องเป็นอักขระ ASCII เท่านั้น",
                reason_key="invalid_base64_non_ascii",
                span=span,
            ) from None
        try:
            if urlsafe:
                raw = base64.urlsafe_b64decode(raw_ascii)
            else:
                raw = base64.b64decode(raw_ascii, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise make_e5xx(
                "E511",
                reason_th=f"รูปแบบฐานหกสิบสี่ (base64) ไม่ถูกต้อง: {exc}",
                reason_key="invalid_base64",
                span=span,
            ) from None
        if len(raw) > max_bytes:
            raise make_e5xx(
                "E514",
                reason_th=f"ขนาด {len(raw)} ไบต์ เกินเพดาน {max_bytes} ไบต์",
                reason_key="bytes_limit_exceeded",
                span=span,
            )
        return cls(raw)

    def get_byte(self, index: int, *, span: SourceSpan = _FALLBACK_SPAN) -> int:
        n = len(self._data)
        if index < -n or index >= n:
            raise make_e5xx(
                "E513",
                reason_th=f"ดัชนี {index} ออกนอกขอบเขตของไบต์ขนาด {n}",
                reason_key="byte_index_out_of_range",
                span=span,
            )
        return self._data[index]

    def slice_bytes(self, start: int, end: int | None) -> ThaiBytes:
        return ThaiBytes(self._data[start:end])

    def concat(self, other: ThaiBytes, *, span: SourceSpan = _FALLBACK_SPAN, max_bytes: int = MAX_BYTES_LENGTH) -> ThaiBytes:
        total = len(self._data) + len(other._data)
        if total > max_bytes:
            raise make_e5xx(
                "E514",
                reason_th=f"ขนาดหลังต่อรวม {total} ไบต์ เกินเพดาน {max_bytes} ไบต์",
                reason_key="bytes_limit_exceeded",
                span=span,
            )
        return ThaiBytes(self._data + other._data)


class ThaiBytesBuilder:
    """Mutable byte builder transitioning permanently to ``CONSUMED`` on ``seal()``."""

    __slots__ = ("_buf", "_consumed", "_max_bytes")
    __hash__ = None  # type: ignore[assignment]

    def __init__(self, *, max_bytes: int = MAX_BYTES_LENGTH) -> None:
        self._buf: bytearray = bytearray()
        self._consumed: bool = False
        self._max_bytes: int = max_bytes

    @property
    def consumed(self) -> bool:
        return self._consumed

    def write(self, data: bytes | ThaiBytes, *, span: SourceSpan = _FALLBACK_SPAN) -> int:
        if self._consumed:
            raise make_e5xx(
                "E516",
                reason_th="ตัวสร้างไบต์ถูกปิดผนึกแล้ว ไม่สามารถเขียนเพิ่มได้",
                reason_key="builder_consumed",
                span=span,
            )
        raw = data.raw if isinstance(data, ThaiBytes) else data
        if len(self._buf) + len(raw) > self._max_bytes:
            raise make_e5xx(
                "E514",
                reason_th=f"ขนาดตัวสร้างไบต์เกินเพดาน {self._max_bytes} ไบต์",
                reason_key="bytes_limit_exceeded",
                span=span,
            )
        self._buf.extend(raw)
        return len(self._buf)

    def seal(self, *, span: SourceSpan = _FALLBACK_SPAN) -> ThaiBytes:
        if self._consumed:
            raise make_e5xx(
                "E516",
                reason_th="ตัวสร้างไบต์ถูกปิดผนึกไปแล้ว",
                reason_key="builder_consumed",
                span=span,
            )
        self._consumed = True
        out = bytes(self._buf)
        self._buf.clear()
        return ThaiBytes(out)


class ThaiUtf8StreamDecoder:
    """Incremental UTF-8 decoder retaining 1–3 trailing bytes across chunk boundaries."""

    __slots__ = ("_decoder", "_finished")
    __hash__ = None  # type: ignore[assignment]

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
        self._finished: bool = False

    def push(self, chunk: ThaiBytes, *, span: SourceSpan = _FALLBACK_SPAN) -> str:
        if self._finished:
            raise make_e5xx(
                "E510",
                reason_th="ตัวถอดรหัสสตรีม UTF-8 ถูกปิดไปแล้ว",
                reason_key="stream_decoder_finished",
                span=span,
            )
        try:
            return self._decoder.decode(chunk.raw, final=False)
        except UnicodeDecodeError as exc:
            raise make_e5xx(
                "E510",
                reason_th=f"พบลำดับไบต์ UTF-8 ไม่ถูกต้องในสตรีมที่ตำแหน่ง {exc.start}",
                reason_key="utf8_stream_decode_error",
                span=span,
            ) from None

    def finish(self, *, span: SourceSpan = _FALLBACK_SPAN) -> str:
        if self._finished:
            return ""
        self._finished = True
        try:
            return self._decoder.decode(b"", final=True)
        except UnicodeDecodeError as exc:
            raise make_e5xx(
                "E510",
                reason_th=f"พบไบต์ UTF-8 ขาดตอนค้างอยู่ตอนจบสตรีม (EOF): {exc.reason}",
                reason_key="utf8_stream_truncated_eof",
                span=span,
            ) from None


class ThaiResource:
    """Managed 5-state resource handle (``ทรัพยากร``), unhashable in ``ThaiDict``."""

    __slots__ = (
        "_handle_id",
        "_kind",
        "_priority",
        "_state",
        "_close_fn",
        "_poison_reason",
        "_lock",
        "__weakref__",
    )
    __hash__ = None  # type: ignore[assignment]

    def __init__(
        self,
        *,
        kind: str,
        close_fn: Callable[[], None],
        priority: int = PRIORITY_FILE,
    ) -> None:
        self._handle_id: int = next_handle_id()
        self._kind: str = kind
        self._priority: int = priority
        self._state: ResourceState = ResourceState.OPEN
        self._close_fn: Callable[[], None] = close_fn
        self._poison_reason: str | None = None
        self._lock: threading.RLock = threading.RLock()

    @property
    def handle_id(self) -> int:
        return self._handle_id

    @property
    def kind(self) -> str:
        return self._kind

    @property
    def priority(self) -> int:
        return self._priority

    @property
    def state(self) -> ResourceState:
        return self._state

    @property
    def state_name(self) -> str:
        return self._state.value

    def ensure_usable(self, *, span: SourceSpan = _FALLBACK_SPAN) -> None:
        with self._lock:
            if self._state is ResourceState.CLOSED:
                raise make_e5xx(
                    "E530",
                    reason_th=f'ทรัพยากร "{self._kind}" (#{self._handle_id}) ปิดไปแล้ว',
                    reason_key="resource_closed",
                    span=span,
                )
            if self._state is ResourceState.POISONED:
                detail = f" ({self._poison_reason})" if self._poison_reason else ""
                raise make_e5xx(
                    "E532",
                    reason_th=f'ทรัพยากร "{self._kind}" (#{self._handle_id}) อยู่ในสถานะเสียหาย POISONED{detail}',
                    reason_key="resource_poisoned",
                    span=span,
                )
            if self._state is ResourceState.CLOSING:
                raise make_e5xx(
                    "E530",
                    reason_th=f'ทรัพยากร "{self._kind}" (#{self._handle_id}) กำลังปิดอยู่',
                    reason_key="resource_closing",
                    span=span,
                )
            if self._state is ResourceState.IN_USE:
                raise make_e5xx(
                    "E533",
                    reason_th=f'ทรัพยากร "{self._kind}" (#{self._handle_id}) กำลังถูกใช้งานอยู่ (IN_USE)',
                    reason_key="resource_in_use",
                    span=span,
                )

    def mark_in_use(self, *, span: SourceSpan = _FALLBACK_SPAN) -> None:
        with self._lock:
            self.ensure_usable(span=span)
            self._state = ResourceState.IN_USE

    def mark_open(self) -> None:
        with self._lock:
            if self._state is ResourceState.IN_USE:
                self._state = ResourceState.OPEN

    def mark_poisoned(self, reason: str) -> None:
        with self._lock:
            self._state = ResourceState.POISONED
            self._poison_reason = reason

    def close(self, *, strict: bool = False, span: SourceSpan = _FALLBACK_SPAN) -> bool:
        """Close the resource deterministically. Returns ``False`` on repeated close unless ``strict=True``."""
        with self._lock:
            if self._state is ResourceState.CLOSED:
                if strict:
                    raise make_e5xx(
                        "E531",
                        reason_th=f'ทรัพยากร "{self._kind}" (#{self._handle_id}) ถูกปิดไปแล้ว',
                        reason_key="resource_double_close",
                        span=span,
                    )
                return False
            if self._state in (ResourceState.IN_USE, ResourceState.CLOSING):
                raise make_e5xx(
                    "E533",
                    reason_th=f'ไม่สามารถปิดทรัพยากร "{self._kind}" (#{self._handle_id}) ขณะกำลังใช้งานหรือปิดอยู่ ({self._state.value})',
                    reason_key="resource_close_while_in_use",
                    span=span,
                )
            if self._state is ResourceState.POISONED:
                detail = f" ({self._poison_reason})" if self._poison_reason else ""
                raise make_e5xx(
                    "E532",
                    reason_th=f'ไม่สามารถปิดทรัพยากร "{self._kind}" (#{self._handle_id}) ที่อยู่ในสถานะ POISONED{detail}',
                    reason_key="resource_poisoned",
                    span=span,
                )
            self._state = ResourceState.CLOSING
            try:
                self._close_fn()
            except Exception as exc:  # noqa: BLE001
                self._state = ResourceState.POISONED
                self._poison_reason = f"{type(exc).__name__}: {exc}"
                if isinstance(exc, LangError):
                    raise
                raise make_e5xx(
                    "E540",
                    reason_th=f'ปิดทรัพยากร "{self._kind}" ล้มเหลว: {exc}',
                    reason_key="resource_close_failed",
                    span=span,
                    upstream={"primary_code": type(exc).__name__},
                ) from None
            self._state = ResourceState.CLOSED
            return True

    def __repr__(self) -> str:
        return f"<ทรัพยากร {self._kind} #{self._handle_id} ({self._state.value})>"

    def __str__(self) -> str:
        return self.__repr__()


class ResourceArena:
    """Deterministic priority-LIFO cleanup arena for ``ThaiResource`` handles."""

    __slots__ = ("_entries", "_seq", "_lock")

    def __init__(self) -> None:
        self._entries: list[tuple[int, int, ThaiResource]] = []
        self._seq: int = 0
        self._lock: threading.RLock = threading.RLock()

    def register(self, resource: ThaiResource) -> ThaiResource:
        with self._lock:
            self._seq += 1
            self._entries.append((resource.priority, -self._seq, resource))
        return resource

    def unregister(self, resource: ThaiResource) -> None:
        with self._lock:
            self._entries = [e for e in self._entries if e[2] is not resource]

    def open_handles(self) -> list[ThaiResource]:
        with self._lock:
            return [
                res
                for _, _, res in self._entries
                if res.state not in (ResourceState.CLOSED,)
            ]

    def close_all(self, *, span: SourceSpan = _FALLBACK_SPAN) -> list[Exception]:
        """Close all registered handles in priority-LIFO order without aborting on first error."""
        with self._lock:
            ordered = sorted(self._entries, key=lambda e: (e[0], e[1]))
            self._entries.clear()
        errors: list[Exception] = []
        for _, _, res in ordered:
            if res.state is ResourceState.CLOSED:
                continue
            try:
                if res.state is ResourceState.IN_USE:
                    res.mark_open()
                res.close(strict=False, span=span)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
        return errors


def value_contains_resource(val: Any, target: ThaiResource, *, _seen: set[int] | None = None) -> bool:
    """Return True if ``target`` escapes through ``val`` (direct or nested container)."""
    if val is target:
        return True
    if _seen is None:
        _seen = set()
    obj_id = id(val)
    if obj_id in _seen:
        return False
    if isinstance(val, (list, tuple)):
        _seen.add(obj_id)
        return any(value_contains_resource(item, target, _seen=_seen) for item in val)
    # Check ThaiDict duck-typed via _data to avoid circular import
    data = getattr(val, "_data", None)
    if isinstance(data, dict):
        _seen.add(obj_id)
        return any(value_contains_resource(v, target, _seen=_seen) for v in data.values())
    return False
