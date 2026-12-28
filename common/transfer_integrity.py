"""上传断点续传与内容校验（SHA-256）。

所有端的上传接口共用这一套约定：
- 普通整文件 PUT：保持老行为，写完整文件后返回 sha256；
- 分块续传：请求头带 `Content-Range: bytes <start>-<end>/<total>`，
  数据先写 `<目标>.part`，start 必须等于已有 .part 大小（否则 409）；
  未到 total 返回 202 + `received`/`next_offset`，到 total 原子替换为正式文件；
- 请求头或表单里的 `X-Content-SHA256` 与最终内容不符时删除临时文件并返回校验失败。
"""

import hashlib
import os
import re
from pathlib import Path

CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+|\*)$", re.IGNORECASE)
CHUNK_SIZE = 1024 * 1024


def parse_content_range(header):
    """解析 Content-Range，返回 (start, end, total) 或 None。"""
    if not isinstance(header, str):
        return None
    match = CONTENT_RANGE_RE.match(header.strip())
    if not match:
        return None
    start = int(match.group(1))
    end = int(match.group(2))
    total_raw = match.group(3)
    total = None if total_raw == "*" else int(total_raw)
    if end < start or (total is not None and end >= total):
        return None
    return start, end, total


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hasher_for_existing(path):
    digest = hashlib.sha256()
    if os.path.exists(path):
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
                digest.update(chunk)
    return digest


def write_resumable(path, data, content_range=None, expected_sha256=None):
    """把一个上传块写入目标路径，支持整文件与 Content-Range 分块续传。

    返回 dict：
      - ok: bool
      - status: "complete" | "partial" | "error"
      - message / received / total / next_offset / sha256 / path
    调用方按 status 映射 HTTP 状态码（complete/partial → 200/202）。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    expected = str(expected_sha256 or "").strip().lower() or None
    payload = data or b""

    if content_range is None:
        tmp = target.with_name(f".{target.name}.upload.tmp")
        with open(tmp, "wb") as handle:
            handle.write(payload)
        digest = sha256_file(tmp)
        if expected and digest != expected:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return {
                "ok": False,
                "status": "error",
                "message": "文件校验失败（SHA-256 不一致）",
                "received": len(payload),
                "sha256": digest,
            }
        os.replace(tmp, target)
        return {
            "ok": True,
            "status": "complete",
            "received": len(payload),
            "total": len(payload),
            "sha256": digest,
            "path": str(target),
        }

    start, end, total = content_range
    part = target.with_name(target.name + ".part")
    existing = part.stat().st_size if part.exists() else 0
    if start != existing:
        return {
            "ok": False,
            "status": "error",
            "message": f"续传偏移不匹配：期望从 {existing} 开始，收到 {start}",
            "received": existing,
            "next_offset": existing,
            "total": total,
        }
    expected_len = end - start + 1
    if len(payload) != expected_len:
        return {
            "ok": False,
            "status": "error",
            "message": f"分块长度不匹配：Content-Range 声明 {expected_len} 字节，实收 {len(payload)}",
            "received": existing,
            "next_offset": existing,
            "total": total,
        }
    with open(part, "ab") as handle:
        handle.write(payload)
    received = existing + len(payload)
    if total is not None and received < total:
        return {
            "ok": True,
            "status": "partial",
            "received": received,
            "next_offset": received,
            "total": total,
        }
    digest = _hasher_for_existing(part).hexdigest()
    if expected and digest != expected:
        try:
            os.remove(part)
        except OSError:
            pass
        return {
            "ok": False,
            "status": "error",
            "message": "文件校验失败（SHA-256 不一致），已删除临时分块",
            "received": 0,
            "sha256": digest,
        }
    os.replace(part, target)
    return {
        "ok": True,
        "status": "complete",
        "received": received,
        "total": received,
        "sha256": digest,
        "path": str(target),
    }


def resumable_error_payload(result):
    """把 write_resumable 的失败结果整理成可让客户端续传的 JSON。"""
    payload = {"status": "error", "message": result.get("message") or "上传失败"}
    if result.get("next_offset") is not None:
        payload["received"] = result.get("received")
        payload["next_offset"] = result["next_offset"]
        payload["total"] = result.get("total")
    return payload
