"""Rebuild an image from its pixels alone, so metadata, location and anything hidden in the file is left behind."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from apps.documents.domain.kinds import MAX_IMAGE_PIXELS, FileKind, FileRefusedError, Refusal

_FORMATS = {FileKind.JPEG: "JPEG", FileKind.PNG: "PNG", FileKind.WEBP: "WEBP"}
_QUALITY = 90


def _redraw(image: Image.Image) -> Image.Image:
    if image.has_transparency_data:
        # Compositing clears the colour of fully transparent pixels, which would otherwise survive unseen.
        return Image.alpha_composite(Image.new("RGBA", image.size), image.convert("RGBA"))
    canvas = Image.new("RGB", image.size)
    canvas.paste(image.convert("RGB"))
    return canvas


def rebuild_image(source: Path, target: Path, kind: FileKind) -> None:
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(source, formats=[_FORMATS[kind]]) as image:
            # Checked from the header, before any pixel is decoded.
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise FileRefusedError(Refusal.TOO_MANY_PIXELS)
            if getattr(image, "is_animated", False) and image.format != "MPO":
                raise FileRefusedError(Refusal.ANIMATED)
            image.load()
            canvas = _redraw(ImageOps.exif_transpose(image))
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise FileRefusedError(Refusal.TOO_MANY_PIXELS) from None
    except (OSError, ValueError, SyntaxError, IndexError, TypeError, KeyError, EOFError):
        raise FileRefusedError(Refusal.DAMAGED) from None
    options = {} if kind is FileKind.PNG else {"quality": _QUALITY}
    canvas.save(target, format=_FORMATS[kind], **options)
