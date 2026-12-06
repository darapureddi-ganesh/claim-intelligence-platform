"""Page images for the model: PDF pages or PNG/JPEG, longest side capped to keep VRAM under 6 GB.
Colour is kept (it helps the stain case)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image

PDF_SCALE = 150 / 72  # render PDFs at 150 dpi, then downsize


def page_images(path: str | Path, max_side: int = 1280) -> list[Image.Image]:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        import pypdfium2  # only needed for PDFs

        pdf = pypdfium2.PdfDocument(str(path))
        try:
            images = [page.render(scale=PDF_SCALE).to_pil() for page in pdf]
        finally:
            pdf.close()
    else:
        with Image.open(path) as im:
            images = [im.copy()]
    out = []
    for im in images:
        im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        out.append(im)
    return out


def png_base64(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")
