"""Validate the actual preview bytes (not just a PNG signature or HTTP 200)."""

import struct
from io import BytesIO

MAX_OGP_BYTES = 4 * 1024 * 1024


def validate_ogp_image(body):
    # Other operational scripts import operations_check for JSON-only helpers.
    from PIL import Image

    if not 0 < len(body) <= MAX_OGP_BYTES:
        raise ValueError('empty or oversized OGP image')
    if (
        len(body) < 24
        or body[:16] != b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'
        or struct.unpack('>II', body[16:24]) != (1200, 630)
    ):
        raise ValueError('expected a 1200x630 PNG')
    with Image.open(BytesIO(body)) as image:
        if image.format != 'PNG' or image.size != (1200, 630):
            raise ValueError('expected a 1200x630 PNG')
        image.verify()
    with Image.open(BytesIO(body)) as image:
        # Normalize palette and inspect visible pixels even for a transparent image.
        rgba = image.convert('RGBA')
        background = Image.new('RGBA', rgba.size, 'white')
        background.alpha_composite(rgba)
        if all(low == high for low, high in background.convert('RGB').getextrema()):
            raise ValueError('single-color OGP placeholder')
