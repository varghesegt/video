"""Playwright headless Chromium 1280x720 YouTube thumbnail renderer for CineForge."""

from __future__ import annotations

import base64
import html
import subprocess
from pathlib import Path

from src.core.config import PROJECT_ROOT, AppSettings
from src.core.schema import SceneGraph


def _to_data_uri(img_path: str | None) -> str:
    if not img_path:
        return ""
    p = Path(img_path)
    if not p.exists():
        return ""
    ext = p.suffix.lower().lstrip(".")
    mime = "image/png" if ext == "png" else "image/jpeg"
    raw = p.read_bytes()
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _pick_hero_visual(scene_graph: SceneGraph) -> tuple[str, str]:
    """Return (cutout_data_uri, bg_data_uri) choosing best resolved cutout & topic backdrop."""
    cutout_uri = ""
    bg_uri = ""
    for shot in scene_graph.shots:
        p = shot.params or {}
        if not cutout_uri and p.get("subject_cutout"):
            cutout_uri = _to_data_uri(str(p["subject_cutout"]))
        if not bg_uri:
            for key in ("bg_image", "article_image", "image_path"):
                if p.get(key):
                    bg_uri = _to_data_uri(str(p[key]))
                    if bg_uri:
                        break
            if not bg_uri:
                for list_key in ("board_photos", "photos", "node_images"):
                    vals = p.get(list_key)
                    if isinstance(vals, list) and vals:
                        bg_uri = _to_data_uri(str(vals[0]))
                        if bg_uri:
                            break
    return cutout_uri, bg_uri


def render_thumbnail_png(
    scene_graph: SceneGraph,
    thumb_text: str,
    out_png: Path,
    settings: AppSettings,
    kicker: str = "DOCUMENTARY",
) -> Path:
    """Render a crisp 1280x720 thumbnail PNG combining hero photo/cutout and <=3-word hook text."""
    cutout_uri, bg_uri = _pick_hero_visual(scene_graph)
    is_light = settings.theme.mode == "light"
    pal = settings.theme.palette
    accent = pal.get("accent_gold", "#F5A623")
    accent2 = pal.get("accent_red", "#E53935")
    bg_hex = pal.get("bg_primary", "#080A0F")

    words = [w for w in thumb_text.strip().upper().split()[:3]] or ["THE", "SHIFT"]
    top_words = words[:-1]
    top_line = html.escape(" ".join(top_words)) if top_words else ""
    hero_word = html.escape(words[-1])
    max_top_token = max((len(w) for w in top_words), default=6)
    top_font = 86 if max_top_token <= 8 else (68 if max_top_token <= 11 else 54)
    hero_font = 110 if len(words[-1]) <= 7 else (86 if len(words[-1]) <= 10 else 68)
    kicker_clean = html.escape(kicker.upper()[:24])

    bg_css = (
        f'background-image:url("{bg_uri}");background-size:cover;background-position:center;'
        if bg_uri
        else f"background:radial-gradient(circle at 70% 45%, {accent}33, {bg_hex});"
    )
    cutout_html = (
        f'<img src="{cutout_uri}" style="position:absolute;right:4%;bottom:0;height:94%;object-fit:contain;filter:drop-shadow(-14px 12px 28px rgba(0,0,0,0.75));z-index:2;" />'
        if cutout_uri
        else (
            f'<div style="position:absolute;right:4%;top:11%;width:38%;height:78%;border-radius:18px;overflow:hidden;border:3px solid {accent};box-shadow:0 24px 60px rgba(0,0,0,0.35);z-index:2;">'
            f'<img src="{bg_uri}" style="width:100%;height:100%;object-fit:cover;display:block;" /></div>'
            if bg_uri
            else ""
        )
    )

    doc_html = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" />
<style>
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  body {{ width:1280px; height:720px; overflow:hidden; position:relative; background:{bg_hex}; font-family:'Inter','Segoe UI',sans-serif; }}
</style></head>
<body>
  <div style="position:absolute;inset:0;{bg_css}filter:{'brightness(0.82) contrast(1.06)' if is_light else 'brightness(0.68) contrast(1.14) saturate(1.15)'};"></div>
  <div style="position:absolute;inset:0;background:linear-gradient(96deg, {'rgba(247,244,236,0.92) 0%, rgba(247,244,236,0.68) 46%, rgba(247,244,236,0.08) 100%' if is_light else 'rgba(8,10,15,0.94) 0%, rgba(8,10,15,0.74) 48%, rgba(8,10,15,0.12) 100%'});z-index:1;"></div>
  {cutout_html}
  <div style="position:absolute;left:5%;top:50%;transform:translateY(-50%);width:50%;z-index:3;">
    <div style="display:inline-block;padding:8px 16px;border-radius:6px;background:{accent2};color:#FFFFFF;font-weight:900;font-size:20px;letter-spacing:0.22em;margin-bottom:22px;">{kicker_clean}</div>
    {f'<div style="font-weight:900;font-size:{top_font}px;line-height:0.96;color:{"#18181B" if is_light else "#F5F2EB"};letter-spacing:-0.02em;text-shadow:0 8px 28px rgba(0,0,0,0.35);overflow-wrap:anywhere;">{top_line}</div>' if top_line else ''}
    <div style="font-weight:900;font-size:{hero_font}px;line-height:0.96;color:{accent};letter-spacing:-0.025em;text-shadow:0 12px 34px rgba(0,0,0,0.45);margin-top:6px;">{hero_word}</div>
  </div>
</body>
</html>"""

    out_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_html = out_png.parent / "_thumb_stage.html"
    tmp_html.write_text(doc_html, encoding="utf-8")

    js_script = (
        "import('playwright').then(async ({chromium}) => {"
        "const b = await chromium.launch({channel:'chromium', headless:true, args:['--headless=new','--no-sandbox']});"
        "const p = await b.newPage({viewport:{width:1280,height:720}, deviceScaleFactor:1});"
        f"await p.goto({tmp_html.resolve().as_uri()!r}, {{waitUntil:'load'}});"
        f"await p.screenshot({{path:{str(out_png.resolve())!r}, type:'png'}});"
        "await b.close();});"
    )
    subprocess.run(["node", "-e", js_script], cwd=str(PROJECT_ROOT), check=True)
    tmp_html.unlink(missing_ok=True)
    return out_png
