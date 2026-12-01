"""Tests for CineForge Studio Web Portal upload, job queue, artifact scanning, and HTTP Range streaming."""

from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx

from src.portal.server import PortalJobManager, make_portal_handler


def test_portal_upload_job_queue_and_range_streaming(tmp_path: Path, monkeypatch) -> None:
    jobs_dir = tmp_path / "jobs"
    uploads_dir = tmp_path / "uploads"
    sample_job = jobs_dir / "demo_job" / "output"
    sample_job.mkdir(parents=True, exist_ok=True)
    mp4_bytes = b"0123456789ABCDEF_FAKE_MP4_STREAM"
    (sample_job / "short_1080x1920.mp4").write_bytes(mp4_bytes)
    (sample_job / "publish_pack.md").write_text("# Demo Pack\nTags: a, b", encoding="utf-8")

    manager = PortalJobManager(jobs_root=jobs_dir, uploads_dir=uploads_dir)
    # Stub out GPU worker execution in unit test so enqueue stays fast & deterministic
    monkeypatch.setattr(manager, "_execute_job", lambda jid: None)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_portal_handler(manager))
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    try:
        with httpx.Client(timeout=5.0) as client:
            r_home = client.get(f"{base}/")
            assert r_home.status_code == 200
            assert "CineForge Studio Portal" in r_home.text

            r_health = client.get(f"{base}/api/health")
            assert r_health.status_code == 200
            assert r_health.json()["status"] == "ok"

            # Upload test file stream
            payload = b"FAKEVIDEO" * 128
            r_up = client.post(
                f"{base}/api/upload?filename=test_clip.mp4",
                headers={"X-File-Name": "test_clip.mp4"},
                content=payload,
            )
            assert r_up.status_code == 200
            up_data = r_up.json()
            assert up_data["size_bytes"] == len(payload)
            assert Path(up_data["abs_path"]).exists()

            # Reject aroll_clip without video_path
            r_bad = client.post(f"{base}/api/jobs", json={"mode": "aroll_clip", "title": "Test Title"})
            assert r_bad.status_code == 400

            # Queue valid job
            r_job = client.post(
                f"{base}/api/jobs",
                json={
                    "mode": "aroll_clip",
                    "title": "DMart Profit Explained",
                    "description": "Highlight high inventory turnover",
                    "video_path": up_data["abs_path"],
                    "format": "short_form",
                    "style": "magnates_dark",
                },
            )
            assert r_job.status_code == 202
            jid = r_job.json()["job_id"]

            r_list = client.get(f"{base}/api/jobs")
            assert r_list.status_code == 200
            job_ids = {j["job_id"] for j in r_list.json()["jobs"]}
            assert {"demo_job", jid}.issubset(job_ids)

            # Verify HTTP Range 206 streaming for HTML5 video preview
            r_range = client.get(
                f"{base}/media/demo_job/output/short_1080x1920.mp4",
                headers={"Range": "bytes=0-9"},
            )
            assert r_range.status_code == 206
            assert r_range.content == b"0123456789"
            assert r_range.headers["content-range"].startswith("bytes 0-9/")
    finally:
        httpd.shutdown()
        httpd.server_close()
