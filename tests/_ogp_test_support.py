from functools import lru_cache
from io import BytesIO

from PIL import Image


@lru_cache(maxsize=2)
def sample_card(*, solid=False):
    image = Image.new('RGB', (1200, 630), 'navy')
    if not solid:
        image.paste('white', (300, 180, 900, 450))
    buf = BytesIO()
    image.save(buf, 'PNG')
    return buf.getvalue()
