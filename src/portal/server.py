"""CineForge Studio Web Portal: upload clips, configure edits, run GPU renders in background, and preview/download exports."""

from __future__ import annotations

import io
import json
import mimetypes
import queue
import re
import threading
import time
import traceback
from contextlib import redirect_stderr, redirect_stdout
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import BaseModel, Field

from src.core.config import PROJECT_ROOT, load_settings

PORTAL_DIR = Path(__file__).resolve().parent
STATIC_INDEX = PORTAL_DIR / "static" / "index.html"
UPLOADS_DIR = PROJECT_ROOT / "raw clips" / "uploads"

MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".md": "text/markdown; charset=utf-8",
}


class PortalJobRequest(BaseModel):
    mode: str = Field(default="aroll_clip", pattern="^(aroll_clip|script_doc)$")
    title: str = Field(min_length=2, max_length=140)
    description: str = ""
    script: str = ""
    video_path: str = ""
    format: str = Field(default="short_form", pattern="^(short_form|long_form)$")
    style: str = "auto"
    export_fb: bool = True
    run_vision_qa: bool = False
    job_id: str = ""


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return (slug[:28] or "project") + f"_{int(time.time()) % 100000}"


class _LogCaptureStream(io.TextIOBase):
    """Stream adapter capturing print/rich output into portal_status.json live."""

    def __init__(self, on_line) -> None:
        self._buf = ""
        self._on_line = on_line

    def write(self, s: str) -> int:
        if not s:
            return 0
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            clean = line.strip()
            if clean:
                self._on_line(clean)
        return len(s)

    def flush(self) -> None:
        if self._buf.strip():
            self._on_line(self._buf.strip())
            self._buf = ""


class PortalJobManager:
    """Thread-safe sequential GPU job runner tracking live progress & artifacts under jobs/."""

    def __init__(self, jobs_root: Path | None = None, uploads_dir: Path | None = None) -> None:
        self.jobs_root = jobs_root or (PROJECT_ROOT / "jobs")
        self.uploads_dir = uploads_dir or UPLOADS_DIR
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._worker_started = False

    def ensure_worker(self) -> None:
        with self._lock:
            if self._worker_started:
                return
            t = threading.Thread(target=self._worker_loop, daemon=True, name="cineforge-portal-worker")
            t.start()
            self._worker_started = True

    def status_file(self, job_id: str) -> Path:
        return self.jobs_root / job_id / "portal_status.json"

    def write_status(self, job_id: str, data: dict[str, Any]) -> None:
        sf = self.status_file(job_id)
        sf.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            sf.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def read_status(self, job_id: str) -> dict[str, Any] | None:
        sf = self.status_file(job_id)
        if sf.exists():
            try:
                return json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                return None
        # Synthesize live status for existing CLI jobs (e.g., dmart_short, e2e_v3_apple)
        jdir = self.jobs_root / job_id
        if not jdir.exists():
            return None
        out_dir = jdir / "output"
        if not out_dir.exists():
            return None
        return self._scan_job_artifacts(job_id, jdir)

    def _scan_job_artifacts(self, job_id: str, jdir: Path, base: dict[str, Any] | None = None) -> dict[str, Any]:
        out_dir = jdir / "output"
        outputs: dict[str, str] = {}
        if out_dir.exists():
            for name in ("short_1080x1920.mp4", "short_4k_2160x3840.mp4", "master_1440p.mp4", "facebook_feed_1080x1350.mp4", "thumbnail_1280x720.png", "publish_pack.md"):
                p = out_dir / name
                if p.exists():
                    outputs[name] = f"/media/{job_id}/output/{name}"

        primary_video = outputs.get("short_1080x1920.mp4") or outputs.get("short_4k_2160x3840.mp4") or outputs.get("master_1440p.mp4") or ""
        qa_frames: list[dict[str, str]] = []
        qf_dir = jdir / "qa_frames"
        if qf_dir.exists():
            for fp in sorted(qf_dir.glob("*.png")):
                qa_frames.append({"shot_id": fp.stem, "url": f"/media/{job_id}/qa_frames/{fp.name}"})

        qa_summary = None
        qa_p = jdir / "06_qa_report.json"
        if qa_p.exists():
            try:
                qd = json.loads(qa_p.read_text(encoding="utf-8"))
                qa_summary = {
                    "passed": qd.get("passed"),
                    "integrated_lufs": qd.get("integrated_lufs"),
                    "true_peak_db": qd.get("true_peak_db"),
                    "issues_count": len(qd.get("issues") or []),
                }
            except Exception:
                pass

        sg_title = job_id
        sg_fmt = "short_form"
        sg_theme = "magnates_dark"
        sg_p = jdir / "01_scene_graph.json"
        if sg_p.exists():
            try:
                sgd = json.loads(sg_p.read_text(encoding="utf-8"))
                sg_title = sgd.get("title") or job_id
                sg_fmt = "short_form" if sgd.get("format") == "shorts" else "long_form"
                sg_theme = sgd.get("theme") or "magnates_dark"
            except Exception:
                pass

        pack_md = ""
        if (out_dir / "publish_pack.md").exists():
            pack_md = (out_dir / "publish_pack.md").read_text(encoding="utf-8")

        res = dict(base or {})
        res.setdefault("job_id", job_id)
        res.setdefault("title", sg_title)
        res.setdefault("format", sg_fmt)
        res.setdefault("style", sg_theme)
        res.setdefault("status", "completed" if primary_video else "unknown")
        res.setdefault("stage", "Completed" if primary_video else "Pending")
        res.setdefault("progress", 100 if primary_video else 0)
        res["primary_video"] = primary_video
        res["outputs"] = outputs
        res["qa_frames"] = qa_frames
        res["qa"] = qa_summary
        res["publish_pack"] = pack_md
        res["updated_at"] = res.get("updated_at") or jdir.stat().st_mtime
        return res

    def list_jobs(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for entry in self.jobs_root.iterdir():
            if not entry.is_dir():
                continue
            st = self.read_status(entry.name)
            if st and (st.get("status") in ("queued", "running", "completed", "failed") or st.get("outputs")):
                if st.get("status") == "completed":
                    st = self._scan_job_artifacts(entry.name, entry, st)
                items.append(st)
        items.sort(key=lambda x: float(x.get("updated_at") or 0), reverse=True)
        return items

    def enqueue(self, req: PortalJobRequest) -> dict[str, Any]:
        self.ensure_worker()
        job_id = req.job_id.strip() or _safe_slug(req.title)
        job_id = re.sub(r"[^a-zA-Z0-9_-]", "_", job_id)
        now = time.time()
        init_state = {
            "job_id": job_id,
            "mode": req.mode,
            "title": req.title,
            "description": req.description,
            "script": req.script,
            "video_path": req.video_path,
            "format": req.format,
            "style": req.style,
            "export_fb": req.export_fb,
            "run_vision_qa": req.run_vision_qa,
            "status": "queued",
            "stage": "Queued for GPU studio pipeline...",
            "progress": 5,
            "logs": [f"[{time.strftime('%H:%M:%S')}] Job '{job_id}' queued ({req.mode} | {req.format})."],
            "created_at": now,
            "updated_at": now,
            "outputs": {},
            "qa_frames": [],
            "qa": None,
            "publish_pack": "",
            "error": "",
        }
        self.write_status(job_id, init_state)
        self._queue.put(job_id)
        return init_state

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                self._execute_job(job_id)
            except Exception as exc:
                st = self.read_status(job_id) or {"job_id": job_id, "logs": []}
                st["status"] = "failed"
                st["stage"] = "Failed"
                st["error"] = f"{exc}\n{traceback.format_exc()}"
                st["updated_at"] = time.time()
                st.setdefault("logs", []).append(f"[ERROR] {exc}")
                self.write_status(job_id, st)
            finally:
                self._queue.task_done()

    def _execute_job(self, job_id: str) -> None:
        st = self.read_status(job_id)
        if not st:
            return
        req = PortalJobRequest.model_validate(st)

        def _update(stage: str, pct: int, log_line: str | None = None) -> None:
            cur = self.read_status(job_id) or dict(st)
            cur["status"] = "running"
            cur["stage"] = stage
            cur["progress"] = pct
            cur["updated_at"] = time.time()
            if log_line:
                logs = list(cur.get("logs") or [])
                logs.append(f"[{time.strftime('%H:%M:%S')}] {log_line}")
                cur["logs"] = logs[-80:]
            self.write_status(job_id, cur)

        def _on_stream_line(line: str) -> None:
            pct = 45
            stage = "Compositing motion graphics & B-roll..."
            if "[capture]" in line:
                pct, stage = 72, "Rendering 60fps broadcast video..."
            elif "Loading weights" in line:
                pct, stage = 50, "Generating cutouts & depth layers..."
            elif "QA:" in line:
                pct, stage = 88, "Auditing mix loudness & frames..."
            _update(stage, pct, line)

        _update("Initializing CineForge pipeline...", 10, f"Starting {req.mode} production for '{req.title}'")

        from src.agents.qa_critic import audit_rendered_video
        from src.agents.researcher import suggest_style_for_topic
        from src.audio.aroll_editor import run_aroll_edit_pipeline
        from src.core.schema import FormatType
        from src.media.packager import build_publish_pack
        from src.render.master_composer import run_refined_script_pipeline
        from src.render.shot_runner import export_facebook_feed_variant
        from src.render.thumbnail_gen import render_thumbnail_png

        resolved_style = suggest_style_for_topic(f"{req.title} {req.description}") if req.style == "auto" else req.style
        settings = load_settings(theme_name=resolved_style)
        fmt = FormatType.SHORTS if req.format == "short_form" else FormatType.LONG_FORM
        job_dir = self.jobs_root / job_id

        stream = _LogCaptureStream(_on_stream_line)
        with redirect_stdout(stream), redirect_stderr(stream):
            if req.mode == "aroll_clip":
                clip_p = Path(req.video_path)
                if not clip_p.is_absolute():
                    clip_p = PROJECT_ROOT / clip_p
                if not clip_p.exists():
                    raise FileNotFoundError(f"Uploaded video clip not found: {clip_p}")
                _update("Cleaning audio, detecting stumbles & planning cuts...", 25, f"Analyzing clip: {clip_p.name}")
                out_mp4, sg, dossier = run_aroll_edit_pipeline(
                    clip_p,
                    req.title,
                    job_id,
                    settings,
                    fmt=fmt,
                    notes=f"{req.description}\n{req.script}".strip(),
                )
                script_pkg = None
                thumb_words = " ".join(w.upper() for w in req.title.split()[:3]) or "THE REAL PLAY"
            else:
                combined_script = "\n\n".join(p for p in (req.script.strip(), req.description.strip()) if p) or req.title
                _update("Refining script, testing hooks & researching visuals...", 25, f"Theme={resolved_style} | Format={fmt.value}")
                out_mp4, sg, script_pkg, dossier = run_refined_script_pipeline(
                    req.title,
                    combined_script,
                    job_id,
                    settings,
                    fmt=fmt,
                )
                thumb_words = script_pkg.recommended_thumb_text

            _update("Running QA loudness & keyframe audit...", 86)
            qa = audit_rendered_video(
                out_mp4,
                job_dir / "05_mix.wav",
                sg,
                job_dir,
                settings,
                run_vision_llm=req.run_vision_qa,
            )

            out_dir = job_dir / "output"
            if req.export_fb:
                _update("Exporting 1080x1350 Facebook/Instagram Feed MP4...", 92, "Encoding 4:5 social feed variant")
                export_facebook_feed_variant(
                    out_mp4,
                    out_dir / "facebook_feed_1080x1350.mp4",
                    is_vertical_source=(fmt == FormatType.SHORTS),
                )

            _update("Generating thumbnail & SEO publish pack...", 96, "Rendering 1280x720 thumbnail & metadata")
            thumb_png = render_thumbnail_png(
                sg,
                thumb_words,
                out_dir / "thumbnail_1280x720.png",
                settings,
                kicker=dossier.domain.replace("_", " "),
            )
            build_publish_pack(sg, out_dir, script_pkg=script_pkg, dossier=dossier, thumbnail_path=thumb_png)

        stream.flush()
        final_state = self.read_status(job_id) or dict(st)
        final_state["status"] = "completed"
        final_state["stage"] = "Production Ready"
        final_state["progress"] = 100
        final_state["style"] = resolved_style
        final_state["updated_at"] = time.time()
        final_state = self._scan_job_artifacts(job_id, job_dir, final_state)
        final_state["qa"] = {
            "passed": qa.passed,
            "integrated_lufs": qa.integrated_lufs,
            "true_peak_db": qa.true_peak_db,
            "issues_count": len(qa.issues),
        }
        final_state.setdefault("logs", []).append(f"[{time.strftime('%H:%M:%S')}] Done! QA passed={qa.passed} LUFS={qa.integrated_lufs}")
        self.write_status(job_id, final_state)


DEFAULT_MANAGER = PortalJobManager()


def make_portal_handler(manager: PortalJobManager):
    """Create a request handler bound to a specific PortalJobManager instance."""

    class PortalHandler(BaseHTTPRequestHandler):
        server_version = "CineForgeStudio/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _serve_file_with_range(self, file_path: Path) -> None:
            if not file_path.exists() or not file_path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                return
            ext = file_path.suffix.lower()
            mime = MIME_MAP.get(ext) or mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
            size = file_path.stat().st_size
            range_hdr = self.headers.get("Range")
            if range_hdr:
                m = re.match(r"bytes=(\d*)-(\d*)", range_hdr)
                if m:
                    start = int(m.group(1)) if m.group(1) else 0
                    end = min(size - 1, int(m.group(2))) if m.group(2) else size - 1
                    chunk_len = max(0, end - start + 1)
                    self.send_response(HTTPStatus.PARTIAL_CONTENT)
                    self.send_header("Content-Type", mime)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(chunk_len))
                    self.end_headers()
                    with file_path.open("rb") as fh:
                        fh.seek(start)
                        remaining = chunk_len
                        while remaining > 0:
                            buf = fh.read(min(262144, remaining))
                            if not buf:
                                break
                            self.wfile.write(buf)
                            remaining -= len(buf)
                    return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with file_path.open("rb") as fh:
                while chunk := fh.read(262144):
                    self.wfile.write(chunk)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path == "/" or path == "/index.html":
                self._serve_file_with_range(STATIC_INDEX)
                return

            if path == "/api/health":
                from src.agents.llm_client import FreeLLMRouter
                settings = load_settings()
                llm = FreeLLMRouter(settings).active_provider_summary()
                keys_state = {
                    "gemini": bool(settings.api_keys.get("GEMINI_API_KEY")),
                    "groq": bool(settings.api_keys.get("GROQ_API_KEY")),
                    "pexels": bool(settings.api_keys.get("PEXELS_API_KEY")),
                    "pixabay": bool(settings.api_keys.get("PIXABAY_API_KEY")),
                }
                self._send_json(200, {"status": "ok", "llm": llm, "keys": keys_state, "jobs_count": len(manager.list_jobs())})
                return

            if path == "/api/jobs":
                self._send_json(200, {"jobs": manager.list_jobs()})
                return

            if path.startswith("/api/jobs/"):
                job_id = path[len("/api/jobs/"):].strip("/")
                st = manager.read_status(job_id)
                if not st:
                    self._send_json(404, {"error": f"Unknown job '{job_id}'"})
                    return
                if st.get("status") == "completed":
                    st = manager._scan_job_artifacts(job_id, manager.jobs_root / job_id, st)
                self._send_json(200, st)
                return

            if path.startswith("/media/"):
                rel = path[len("/media/"):].lstrip("/")
                safe_target = (manager.jobs_root / rel).resolve()
                if not str(safe_target).startswith(str(manager.jobs_root.resolve())):
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return
                self._serve_file_with_range(safe_target)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path == "/api/config/keys":
                import os as _os
                data = self._read_json_body()
                allowed = ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "PEXELS_API_KEY", "PIXABAY_API_KEY", "FREESOUND_API_KEY")
                env_path = PROJECT_ROOT / ".env"
                existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
                kv: dict[str, str] = {}
                for ln in existing_lines:
                    if "=" in ln and not ln.lstrip().startswith("#"):
                        k, v = ln.split("=", 1)
                        kv[k.strip()] = v.strip()
                for k in allowed:
                    val = data.get(k)
                    if isinstance(val, str) and val.strip():
                        kv[k] = val.strip()
                        _os.environ[k] = val.strip()
                out_lines = [f"{k}={kv.get(k, '')}" for k in (*allowed, *(x for x in kv if x not in allowed))]
                env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
                self._send_json(200, {"saved": True, "configured": [k for k in allowed if kv.get(k)]})
                return

            if path == "/api/upload":
                qs = parse_qs(parsed.query)
                raw_name = unquote(self.headers.get("X-File-Name") or (qs.get("filename") or ["clip.mp4"])[0])
                clean_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(raw_name).name)
                if not clean_name:
                    clean_name = "upload.mp4"
                manager.uploads_dir.mkdir(parents=True, exist_ok=True)
                dest = manager.uploads_dir / f"{int(time.time())}_{clean_name}"
                total_len = int(self.headers.get("Content-Length") or 0)
                if total_len <= 0:
                    self._send_json(400, {"error": "Empty upload body"})
                    return
                remaining = total_len
                with dest.open("wb") as fh:
                    while remaining > 0:
                        chunk = self.rfile.read(min(262144, remaining))
                        if not chunk:
                            break
                        fh.write(chunk)
                        remaining -= len(chunk)
                try:
                    rel_path = dest.relative_to(PROJECT_ROOT).as_posix()
                except ValueError:
                    rel_path = str(dest)
                self._send_json(200, {"video_path": rel_path, "abs_path": str(dest), "filename": dest.name, "size_bytes": dest.stat().st_size})
                return

            if path == "/api/jobs":
                try:
                    data = self._read_json_body()
                    req = PortalJobRequest.model_validate(data)
                except Exception as exc:
                    self._send_json(400, {"error": f"Invalid job request: {exc}"})
                    return
                if req.mode == "aroll_clip" and not req.video_path.strip():
                    self._send_json(400, {"error": "Please upload a video first for 'aroll_clip' mode."})
                    return
                created = manager.enqueue(req)
                self._send_json(202, created)
                return

            m = re.match(r"^/api/jobs/([^/]+)/reprompt$", path)
            if m:
                job_id = m.group(1)
                data = self._read_json_body()
                shot_id = str(data.get("shot_id") or "").strip()
                instruction = str(data.get("instruction") or "").strip()
                if not shot_id or not instruction:
                    self._send_json(400, {"error": "Both shot_id and instruction are required"})
                    return
                from src.render.master_composer import reprompt_shot_in_job

                st = manager.read_status(job_id) or {}
                settings = load_settings(theme_name=st.get("style") or "magnates_dark")
                job_dir = manager.jobs_root / job_id
                try:
                    reprompt_shot_in_job(job_dir, shot_id, instruction, settings)
                    updated = manager._scan_job_artifacts(job_id, job_dir, st)
                    self._send_json(200, updated)
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

    return PortalHandler


def run_portal_server(host: str = "127.0.0.1", port: int = 8787) -> None:
    """Start the CineForge Studio web portal HTTP server cleanly."""
    DEFAULT_MANAGER.ensure_worker()
    httpd = ThreadingHTTPServer((host, port), make_portal_handler(DEFAULT_MANAGER))
    print(f"CineForge Studio Portal running at http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()
