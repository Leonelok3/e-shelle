import io
import secrets

from django.core.files.base import ContentFile
from PIL import Image, ImageOps


def clean_avatar(upload):
    if not 0 < upload.size <= 5 * 1024**2:
        raise ValueError
    try:
        with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 16000000 or getattr(image, "is_animated", False):
                raise ValueError
            image.thumbnail((1200, 1200))
            pixels = ImageOps.exif_transpose(image).convert("RGBA")
            clean = Image.new("RGB", pixels.size, "white")
            clean.paste(pixels, mask=pixels.getchannel("A"))
            data = io.BytesIO()
            clean.save(data, "JPEG", quality=88)
            return ContentFile(data.getvalue(), name=secrets.token_hex(16) + ".jpg")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError from exc
