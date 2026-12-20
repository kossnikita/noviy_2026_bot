from __future__ import annotations

from io import BytesIO

import qrcode


def make_qr_png_bytes(data: str) -> bytes:
    image = qrcode.make(data)
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


_make_qr_png_bytes = make_qr_png_bytes
