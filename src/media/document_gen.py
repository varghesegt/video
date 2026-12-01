"""Procedural high-DPI newspaper/SEC document texture generator."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def generate_document_card_png(
    output_path: Path,
    publication: str,
    date_str: str,
    headline: str,
    quote: str,
) -> Path:
    """Render a crisp 1400x1000 aged-paper editorial document PNG for 3D textures or previews."""
    w, h = 1400, 1000
    img = Image.new("RGB", (w, h), (239, 233, 220))
    draw = ImageDraw.Draw(img)

    try:
        title_font = ImageFont.truetype("georgia.ttf", 58)
        header_font = ImageFont.truetype("georgia.ttf", 28)
        body_font = ImageFont.truetype("georgia.ttf", 32)
    except OSError:
        title_font = ImageFont.load_default()
        header_font = ImageFont.load_default()
        body_font = ImageFont.load_default()

    draw.rectangle((72, 68, w - 72, 74), fill=(21, 23, 28))
    draw.text((72, 86), publication.upper(), fill=(21, 23, 28), font=header_font)
    draw.text((900, 86), date_str.upper(), fill=(85, 90, 102), font=header_font)
    draw.rectangle((72, 134, w - 72, 137), fill=(21, 23, 28))

    # Wrap headline
    y = 175
    words = headline.split()
    line = ""
    for word in words:
        cand = f"{line} {word}".strip()
        if draw.textlength(cand, font=title_font) > w - 160:
            draw.text((72, y), line, fill=(21, 23, 28), font=title_font)
            y += 70
            line = word
        else:
            line = cand
    if line:
        draw.text((72, y), line, fill=(21, 23, 28), font=title_font)
        y += 85

    draw.rectangle((72, y, w - 72, y + 2), fill=(184, 176, 160))
    y += 38

    # Wrap quote
    q_line = ""
    for word in quote.split():
        cand = f"{q_line} {word}".strip()
        if draw.textlength(cand, font=body_font) > w - 160:
            draw.text((72, y), q_line, fill=(38, 41, 50), font=body_font)
            y += 52
            q_line = word
        else:
            q_line = cand
    if q_line:
        draw.text((72, y), q_line, fill=(38, 41, 50), font=body_font)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG")
    return output_path
