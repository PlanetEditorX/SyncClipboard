"""扫码配对工具：把连接信息生成二维码 + 可复制的配对链接。

借鉴 NectarLink 的 QR 配对：手机相机扫码打开 `syncclipboard://pair?...`，
Android 客户端自动填入服务器地址、端口、密钥与本机名称（见
android MainActivity 的 deep link 处理）。
"""

import socket
import struct
import zlib
from urllib.parse import quote, urlencode

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap

from common.pair_token import create_pair_token

LOCAL_HOST_ALIASES = {"127.0.0.1", "localhost", "::1", "[::1]", ""}


def guess_lan_address():
    """取本机出口网卡地址（UDP connect 不会真的发包）；失败回退主机名解析。"""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
        finally:
            probe.close()
    except OSError:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def resolve_pair_host(configured_host):
    """本机地址对手机不可达，换成同一台机器的局域网地址。"""
    host = str(configured_host or "").strip()
    if host.lower() in LOCAL_HOST_ALIASES:
        return guess_lan_address()
    return host


def build_pair_link(config, token=None):
    host = resolve_pair_host(getattr(config, "server_host", ""))
    port = getattr(config, "server_port", 8000)
    key = str(getattr(config, "key", "") or "")
    name = getattr(config, "local_name", "")
    file_port = getattr(config, "file_server_port", 8899)
    params = {
        "host": host,
        "port": port,
        "name": name,
        "file_port": file_port,
    }
    if token is None and key:
        token = create_pair_token(key)
    if token:
        params["token"] = str(token)
    else:
        params["key"] = key
    query = urlencode(params, quote_via=quote)
    return f"syncclipboard://pair?{query}"


def qr_png_bytes(matrix, scale=8):
    if not matrix or not matrix[0]:
        raise ValueError("二维码矩阵为空")
    size = len(matrix) * scale
    rows = []
    for row in matrix:
        pixels = bytearray()
        for dark in row:
            pixels.extend((b"\x00\x00\x00" if dark else b"\xff\xff\xff") * scale)
        rows.append((b"\x00" + bytes(pixels)) * scale)
    raw = b"".join(rows)

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def make_qr_pixmap(text, size=220):
    """鎶婃枃鏈敓鎴愪簩缁寸爜 QPixmap锛泀rcode 涓嶅彲鐢ㄦ椂杩斿洖 None銆?"""
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_M
    except ImportError:
        return None
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    pixmap = QPixmap()
    if not pixmap.loadFromData(qr_png_bytes(qr.get_matrix()), "PNG"):
        return None
    return pixmap.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
