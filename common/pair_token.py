"""一次性扫码配对令牌：客户端用共享密钥签发，服务端校验并防重放。"""

import base64
import hashlib
import hmac
import json
import secrets
import time

PAIR_TOKEN_TTL_SECONDS = 120


def _b64encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(text):
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def create_pair_token(key, ttl=PAIR_TOKEN_TTL_SECONDS, now=None):
    """用共享密钥签发带过期时间与随机 nonce 的配对令牌。"""
    secret = str(key or "")
    if not secret:
        raise ValueError("共享密钥为空，无法生成配对令牌")
    issued = int(time.time() if now is None else now)
    payload = {
        "nonce": secrets.token_urlsafe(16),
        "exp": issued + max(1, int(ttl)),
    }
    body = _b64encode(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(
            "utf-8"
        )
    )
    signature = hmac.new(
        secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{body}.{_b64encode(signature)}"


def parse_pair_token(key, token, now=None):
    """校验签名与过期时间，成功返回 {'nonce': str, 'exp': int}，否则返回 None。"""
    secret = str(key or "")
    if not secret or not isinstance(token, str):
        return None
    parts = token.strip().split(".")
    if len(parts) != 2:
        return None
    body, signature = parts
    expected = hmac.new(
        secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256
    ).digest()
    try:
        actual = _b64decode(signature)
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(actual, expected):
        return None
    try:
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    nonce = str(payload.get("nonce") or "").strip()
    try:
        expires = int(payload.get("exp"))
    except (TypeError, ValueError):
        return None
    current = int(time.time() if now is None else now)
    if not nonce or expires < current:
        return None
    return {"nonce": nonce, "exp": expires}
