"""Проверка TON-платежа (чистая логика). Подписка активируется ТОЛЬКО при verdict.ok."""
from __future__ import annotations
import base64
import binascii
import re
from dataclasses import dataclass
from decimal import Decimal

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


class AddressError(ValueError):
    pass


def _crc16(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def normalize_address(addr: str) -> str:
    """Любой формат (raw '0:abc..' или user-friendly EQ../UQ..) -> 'wc:hexhash' в нижнем регистре."""
    a = (addr or "").strip()
    if ":" in a:
        wc, h = a.split(":", 1)
        if not _HEX64.match(h) or not re.fullmatch(r"-?\d+", wc):
            raise AddressError("bad raw address")
        return f"{int(wc)}:{h.lower()}"
    try:
        raw = base64.urlsafe_b64decode(a.replace("+", "-").replace("/", "_") + "=" * (-len(a) % 4))
    except (binascii.Error, ValueError) as e:
        raise AddressError("bad base64") from e
    if len(raw) != 36 or _crc16(raw[:34]) != int.from_bytes(raw[34:], "big"):
        raise AddressError("bad friendly address")
    wc = raw[1] - 256 if raw[1] > 127 else raw[1]
    return f"{wc}:{raw[2:34].hex()}"


def to_friendly(raw: str, bounceable: bool = False) -> str:
    """Нужна для тестов и скриптов."""
    wc, h = raw.split(":")
    body = bytes([0x11 if bounceable else 0x51, int(wc) & 0xFF]) + bytes.fromhex(h)
    return base64.urlsafe_b64encode(body + _crc16(body).to_bytes(2, "big")).decode()


@dataclass(frozen=True)
class Tx:
    hash: str
    destination: str
    amount_nano: int
    comment: str
    success: bool
    utime: int = 0          # unix-время транзакции


@dataclass(frozen=True)
class Expected:
    address: str
    amount_nano: int
    memo: str
    not_before: int = 0     # транзакция не может быть старше создания платежа


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str


def verify(tx: Tx | None, exp: Expected, used_hashes: set[str]) -> Verdict:
    if tx is None:
        return Verdict(False, "transaction_not_found")
    if not tx.success:
        return Verdict(False, "transaction_failed")
    if tx.hash in used_hashes:
        return Verdict(False, "transaction_already_used")
    try:
        if normalize_address(tx.destination) != normalize_address(exp.address):
            return Verdict(False, "wrong_destination")
    except AddressError:
        return Verdict(False, "invalid_address")
    if tx.amount_nano < exp.amount_nano:
        return Verdict(False, "amount_too_low")
    if not exp.memo or tx.comment.strip() != exp.memo:
        return Verdict(False, "memo_mismatch")
    if tx.utime < exp.not_before:
        return Verdict(False, "transaction_too_old")
    return Verdict(True, "verified")


def ton_to_nano(ton: float | str) -> int:
    return int(Decimal(str(ton)) * Decimal(10**9))
