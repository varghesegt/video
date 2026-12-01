"""CineForge CLI entrypoint and Milestone 0 environment diagnostics."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from src.core.config import PROJECT_ROOT, load_settings
from src.core.vram_guard import query_nvidia_vram

app = typer.Typer(help="CineForge: $0 MagnatesMedia 3D Documentary & Shorts Engine", no_args_is_help=True)
console = Console()


@app.callback()
def main() -> None:
    """CineForge CLI."""


@app.command()
def doctor() -> None:
    """Verify CUDA PyTorch, RTX 3050 VRAM, FFmpeg NVENC, Node.js, and Playwright WebGL."""
    settings = load_settings()
    table = Table(title="CineForge Environment Diagnostics")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Details")

    all_ok = True

    # 1. GPU / nvidia-smi
    gpu = query_nvidia_vram()
    if gpu:
        name, total, free = gpu
        table.add_row("NVIDIA GPU", "[green]OK[/green]", f"{name} ({total} MiB total, {free} MiB free)")
    else:
        all_ok = False
        table.add_row("NVIDIA GPU", "[red]FAIL[/red]", "nvidia-smi not accessible")

    # 2. PyTorch CUDA
    try:
        import torch

        if torch.cuda.is_available():
            dev_name = torch.cuda.get_device_name(0)
            table.add_row("PyTorch CUDA", "[green]OK[/green]", f"torch {torch.__version__} -> {dev_name}")
        else:
            all_ok = False
            table.add_row("PyTorch CUDA", "[red]FAIL[/red]", f"torch {torch.__version__} (CUDA unavailable)")
    except Exception as exc:
        all_ok = False
        table.add_row("PyTorch CUDA", "[red]FAIL[/red]", str(exc))

    # 3. FFmpeg + NVENC + libass
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        encoders = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], text=True, stderr=subprocess.STDOUT)
        filters = subprocess.check_output(["ffmpeg", "-hide_banner", "-filters"], text=True, stderr=subprocess.STDOUT)
        has_nvenc = "h264_nvenc" in encoders and "hevc_nvenc" in encoders
        has_ass = " ass " in filters
        if has_nvenc and has_ass:
            table.add_row("FFmpeg NVENC+ASS", "[green]OK[/green]", "h264_nvenc, hevc_nvenc, libass ready")
        else:
            all_ok = False
            table.add_row("FFmpeg NVENC+ASS", "[red]FAIL[/red]", f"nvenc={has_nvenc}, libass={has_ass}")
    else:
        all_ok = False
        table.add_row("FFmpeg NVENC+ASS", "[red]FAIL[/red]", "ffmpeg not found in PATH")

    # 4. Node.js + Playwright Chromium WebGL check
    node_bin = shutil.which("node")
    if node_bin:
        node_ver = subprocess.check_output(["node", "--version"], text=True).strip()
        renderer_pkg = PROJECT_ROOT / "node_modules" / "playwright"
        if renderer_pkg.exists():
            webgl_check = subprocess.run(
                [
                    "node",
                    "-e",
                    (
                        "import('playwright').then(async ({chromium}) => {"
                        "const b = await chromium.launch({headless:true, args:['--use-gl=angle','--use-angle=d3d11','--enable-webgl','--ignore-gpu-blocklist']});"
                        "const p = await b.newPage();"
                        "const ok = await p.evaluate(() => { const c=document.createElement('canvas'); return !!(c.getContext('webgl2')||c.getContext('webgl')); });"
                        "await b.close(); console.log(ok ? 'WEBGL_OK' : 'WEBGL_FAIL'); process.exit(ok?0:1);});"
                    ),
                ],
                cwd=PROJECT_ROOT,
                text=True,
                capture_output=True,
            )
            if webgl_check.returncode == 0 and "WEBGL_OK" in webgl_check.stdout:
                table.add_row("Node + WebGL", "[green]OK[/green]", f"Node {node_ver} + Playwright Chromium WebGL2 active")
            else:
                all_ok = False
                table.add_row("Node + WebGL", "[red]FAIL[/red]", webgl_check.stderr.strip() or "WebGL check failed")
        else:
            all_ok = False
            table.add_row("Node + WebGL", "[yellow]PENDING[/yellow]", f"Node {node_ver} ready; run npm install")
    else:
        all_ok = False
        table.add_row("Node + WebGL", "[red]FAIL[/red]", "node not found")

    # 5. Directories & Config
    for rel in (
        settings.pipeline.paths.music_dir,
        settings.pipeline.paths.sfx_dir,
        settings.pipeline.paths.fonts_dir,
        settings.pipeline.paths.textures_dir,
        settings.pipeline.paths.cache_dir,
        settings.pipeline.paths.jobs_dir,
    ):
        Path(PROJECT_ROOT / rel).mkdir(parents=True, exist_ok=True)
    table.add_row("Workspace Config", "[green]OK[/green]", f"Theme={settings.theme.name}, FPS={settings.pipeline.render.fps}")

    console.print(table)
    if not all_ok:
        raise typer.Exit(code=1)


@app.command("audio-test")
def audio_test(
    job_id: str = typer.Option("m1_audio_smoke", help="Job folder name under jobs/"),
) -> None:
    """Milestone 1 verification: Kokoro narration -> Whisper alignment -> 3-track LUFS soundscape."""
    from src.audio.aligner import align_audio_words
    from src.audio.sound_mixer import measure_loudness, mix_soundscape
    from src.audio.tts_kokoro import synthesize_narration
    from src.core.schema import SfxCue

    settings = load_settings()
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    script = (
        "In 2008, a single spreadsheet error nearly erased four trillion dollars overnight. "
        "[PAUSE:600ms] Nobody on Wall Street noticed—until the trading floor went completely silent."
    )
    narration_wav = job_dir / "02_narration.wav"
    alignment_json = job_dir / "alignment.json"
    mix_wav = job_dir / "05_mix.wav"

    console.print("[cyan]1/3 Synthesizing Kokoro-82M narration...[/cyan]")
    synthesize_narration(script, narration_wav, settings)

    console.print("[cyan]2/3 Running faster-whisper word alignment on CUDA...[/cyan]")
    words = align_audio_words(narration_wav, alignment_json, settings)
    console.print(f"[green]Aligned {len(words)} words[/green] -> {alignment_json}")

    console.print("[cyan]3/3 Mixing 3-track soundscape (-14 LUFS + sidechain ducking)...[/cyan]")
    cues = [
        SfxCue(name="sub_boom", at_ms=100, gain_db=-8.0),
        SfxCue(name="whoosh_deep", at_ms=4200, gain_db=-9.0),
    ]
    mix_soundscape(narration_wav, mix_wav, cues, settings)
    lufs, tp = measure_loudness(mix_wav)
    console.print(f"[bold green]Audio Test Passed![/bold green] Mix={mix_wav} | I={lufs:.2f} LUFS | TP={tp:.2f} dBTP")


@app.command("render-smoke")
def render_smoke(
    job_id: str = typer.Option("m2_render_smoke", help="Job folder name under jobs/"),
    style: str = typer.Option("magnates_dark", help="Theme style preset (magnates_dark | warm_essay)"),
) -> None:
    """Milestone 2 verification: render all 7 3D primitives in 16:9 and 9:16 + preview frames."""
    from src.core.schema import FormatType
    from src.render.shot_runner import concat_shots_nvenc, render_scene_graph_shots
    from tests.test_render_smoke import build_smoke_scene_graph

    settings = load_settings(theme_name=style)
    base_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id

    for fmt in (FormatType.LONG_FORM, FormatType.SHORTS):
        console.print(f"[cyan]Rendering all 7 3D primitives ({fmt.value})...[/cyan]")
        sg = build_smoke_scene_graph(fmt)
        fmt_dir = base_dir / fmt.value
        shots = render_scene_graph_shots(sg, fmt_dir, settings)
        out_mp4 = fmt_dir / f"showcase_{fmt.value}.mp4"
        concat_shots_nvenc(shots, out_mp4, post_grade=settings.theme.post_grade)
        # Extract sample preview keyframes for quick inspection
        preview_dir = fmt_dir / "previews"
        preview_dir.mkdir(parents=True, exist_ok=True)
        for shot_path in shots:
            png_out = preview_dir / f"{shot_path.stem}.png"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    "00:00:01.1",
                    "-i",
                    str(shot_path),
                    "-frames:v",
                    "1",
                    str(png_out),
                ],
                check=True,
            )
        console.print(f"[bold green]Rendered {fmt.value}[/bold green] -> {out_mp4}")


@app.command("asset-test")
def asset_test(
    query: str = typer.Option("New York Stock Exchange building", help="Archival Wikimedia query"),
    job_id: str = typer.Option("m3_asset_smoke", help="Job folder name under jobs/"),
) -> None:
    """Milestone 3 verification: Wikimedia fetch -> Depth Anything V2 -> rembg -> 3D Parallax render."""
    from src.agents.broll_scout import populate_scene_graph_assets
    from src.core.schema import CameraPreset, FormatType, PrimitiveType, SceneGraph, SceneNode
    from src.render.shot_runner import render_scene_graph_shots

    settings = load_settings()
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    sg = SceneGraph(
        job_id=job_id,
        title="Milestone 3 Asset Verification",
        format=FormatType.LONG_FORM,
        fps=30,
        width=1920,
        height=1080,
        shots=[
            SceneNode(
                shot_id="m3_parallax_real",
                primitive=PrimitiveType.DEPTH_PARALLAX,
                start_ms=0,
                end_ms=2500,
                camera=CameraPreset.ORBIT_RIGHT,
                accent_color="#F5A623",
                asset_query=query,
                params={"label_badge": query.upper(), "enable_cutout": True},
            )
        ],
    )
    console.print(f"[cyan]1/2 Resolving Wikimedia asset + Depth Anything V2 + rembg for '{query}'...[/cyan]")
    sg = populate_scene_graph_assets(sg, job_dir, settings)
    shot = sg.shots[0]
    console.print(
        f"[green]Prepared[/green] bg={shot.params.get('bg_image')} | "
        f"depth={shot.params.get('depth_map')} | cutout={shot.params.get('subject_cutout')}"
    )
    console.print("[cyan]2/2 Rendering real 2.5D DepthParallax3D shot...[/cyan]")
    outs = render_scene_graph_shots(sg, job_dir, settings)
    console.print(f"[bold green]Asset Test Passed![/bold green] Rendered -> {outs[0]}")


@app.command("generate-long")
def generate_long(
    prompt: str = typer.Argument(..., help="Documentary topic prompt"),
    job_id: str = typer.Option("demo_long", help="Job folder name under jobs/"),
    duration_sec: int = typer.Option(45, help="Target documentary duration in seconds"),
    style: str = typer.Option("auto", help="Theme preset: auto | magnates_dark | warm_essay | cyber_hud | noir_mystery"),
) -> None:
    """Milestone 4 verification: end-to-end 1440p documentary from a prompt."""
    from src.agents.researcher import suggest_style_for_topic
    from src.render.master_composer import run_long_form_pipeline

    resolved_style = suggest_style_for_topic(prompt) if style == "auto" else style
    settings = load_settings(theme_name=resolved_style)
    console.print(f"[cyan]Running Long-Form 3D pipeline ({resolved_style}) for:[/cyan] {prompt}")
    out_mp4, sg = run_long_form_pipeline(prompt, job_id, settings, target_duration_sec=duration_sec)
    console.print(
        f"[bold green]Long-Form Master Complete![/bold green] "
        f"Shots={len(sg.shots)} | Output={out_mp4}"
    )


@app.command("generate")
def generate(
    prompt: str = typer.Argument(..., help="Documentary topic prompt"),
    job_id: str = typer.Option("cineforge_run", help="Job folder name under jobs/"),
    duration_sec: int = typer.Option(60, help="Target long-form documentary duration in seconds"),
    num_shorts: int = typer.Option(1, help="Number of 9:16 Shorts/Reels to produce (1-3)"),
    style: str = typer.Option("auto", help="Theme preset: auto | magnates_dark | warm_essay | cyber_hud | noir_mystery"),
    skip_qa_vision: bool = typer.Option(False, help="Skip Gemini Vision QA check"),
) -> None:
    """Full end-to-end pipeline: 1440p Long-Form MP4 + 1080x1920 Shorts/Reels + QA Critic."""
    from src.agents.director import DirectorPlan
    from src.agents.hook_scorer import generate_thumb_candidates
    from src.agents.qa_critic import audit_rendered_video
    from src.agents.researcher import ResearchDossier, suggest_style_for_topic
    from src.agents.shorts_miner import build_shorts_outputs
    from src.render.master_composer import run_long_form_pipeline

    resolved_style = suggest_style_for_topic(prompt) if style == "auto" else style
    settings = load_settings(theme_name=resolved_style)
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id

    console.print(f"[cyan][1/4] Producing 1440p Long-Form ({resolved_style}) for:[/cyan] {prompt}")
    long_mp4, long_sg = run_long_form_pipeline(prompt, job_id, settings, target_duration_sec=duration_sec)

    plan = DirectorPlan.model_validate_json((job_dir / "01_director_plan.json").read_text(encoding="utf-8"))
    dossier = ResearchDossier.model_validate_json((job_dir / "00_dossier.json").read_text(encoding="utf-8"))

    console.print(f"[cyan][2/4] Auditing Long-Form master...[/cyan]")
    long_qa = audit_rendered_video(
        long_mp4,
        job_dir / "05_mix.wav",
        long_sg,
        job_dir,
        settings,
        run_vision_llm=not skip_qa_vision,
    )
    console.print(
        f"Long QA: passed={long_qa.passed} | LUFS={long_qa.integrated_lufs} | "
        f"TP={long_qa.true_peak_db} | issues={len(long_qa.issues)}"
    )

    console.print(f"[cyan][3/4] Mining & rendering {num_shorts} Shorts/Reels (1080x1920)...[/cyan]")
    shorts_outs = build_shorts_outputs(prompt, job_dir, plan, dossier, settings, num_shorts=num_shorts)

    console.print("[cyan][4/4] Auditing Shorts/Reels...[/cyan]")
    for short_mp4, short_sg in shorts_outs:
        arc_id = short_mp4.stem.replace("_1080x1920", "")
        arc_dir = job_dir / "shorts_work" / arc_id
        s_qa = audit_rendered_video(
            short_mp4,
            arc_dir / "05_mix.wav",
            short_sg,
            arc_dir,
            settings,
            run_vision_llm=not skip_qa_vision,
        )
        console.print(
            f"Short {arc_id}: passed={s_qa.passed} | LUFS={s_qa.integrated_lufs} | Out={short_mp4}"
        )

    console.print(f"[bold green]All deliverables ready under:[/bold green] {job_dir / 'output'}")


@app.command("produce")
def produce(
    title: str = typer.Option(..., "--title", help="Video title (evaluated against mobile/desktop cuts & hook promise)"),
    script: str = typer.Option(..., "--script", help="Path to script .txt file OR inline script text"),
    job_id: str = typer.Option("cineforge_prod", help="Job folder name under jobs/"),
    format: str = typer.Option("long_form", "--format", help="Output format: long_form | short_form"),
    style: str = typer.Option("auto", help="Theme preset: auto | magnates_dark | warm_essay | cyber_hud | noir_mystery"),
    export_fb: bool = typer.Option(False, help="Also export 1080x1350 (4:5) Facebook/Instagram Feed MP4"),
    skip_qa_vision: bool = typer.Option(False, help="Skip Gemini Vision QA check"),
) -> None:
    """Title + Script -> Retention Script Surgery -> Unique 3D/Mixed-Media Video -> Export + Thumbnail + Publish Pack."""
    from src.agents.hook_scorer import generate_thumb_candidates
    from src.agents.qa_critic import audit_rendered_video
    from src.agents.researcher import suggest_style_for_topic
    from src.core.schema import FormatType
    from src.media.packager import build_publish_pack
    from src.render.master_composer import run_refined_script_pipeline
    from src.render.shot_runner import export_facebook_feed_variant
    from src.render.thumbnail_gen import render_thumbnail_png

    script_p = Path(script)
    raw_script = script_p.read_text(encoding="utf-8") if script_p.exists() else script

    resolved_style = suggest_style_for_topic(title) if style == "auto" else style
    settings = load_settings(theme_name=resolved_style)
    fmt = FormatType.SHORTS if format.strip().lower() in ("short", "shorts", "short_form", "reels") else FormatType.LONG_FORM
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id

    console.print(f"[cyan][1/4] Analyzing Title + Refining Script & Rendering ({resolved_style} | {fmt.value})...[/cyan]")
    out_mp4, sg, script_pkg, dossier = run_refined_script_pipeline(title, raw_script, job_id, settings, fmt=fmt)
    console.print(
        f"[green]Hook Upgraded:[/green] {script_pkg.winning_hook.verdict}/100 ({script_pkg.winning_hook.band} | {script_pkg.winning_hook.matched_formula})"
    )

    console.print("[cyan][2/4] Auditing video audio & frames...[/cyan]")
    qa = audit_rendered_video(
        out_mp4,
        job_dir / "05_mix.wav",
        sg,
        job_dir,
        settings,
        run_vision_llm=not skip_qa_vision,
    )
    console.print(f"QA: passed={qa.passed} | LUFS={qa.integrated_lufs} | TP={qa.true_peak_db} | issues={len(qa.issues)}")

    out_dir = job_dir / "output"
    fb_out = None
    if export_fb:
        console.print("[cyan][3/4] Exporting 1080x1350 (4:5) Facebook/IG Feed variant...[/cyan]")
        fb_out = export_facebook_feed_variant(
            out_mp4,
            out_dir / "facebook_feed_1080x1350.mp4",
            is_vertical_source=(fmt == FormatType.SHORTS),
        )

    console.print("[cyan][4/4] Rendering 1280x720 Thumbnail & Publish Pack...[/cyan]")
    thumb_png = render_thumbnail_png(
        sg,
        script_pkg.recommended_thumb_text,
        out_dir / "thumbnail_1280x720.png",
        settings,
        kicker=dossier.domain.replace("_", " "),
    )
    pack_md, pack_data = build_publish_pack(sg, out_dir, script_pkg=script_pkg, dossier=dossier, thumbnail_path=thumb_png)

    console.print(f"[bold green]Production Complete![/bold green] Video={out_mp4}")
    if fb_out:
        console.print(f"Facebook 4:5 Feed={fb_out}")
    console.print(f"Thumbnail={thumb_png} | Pack={pack_md} (Chapters Valid={pack_data['chapters_valid']})")


@app.command("reprompt")
def reprompt(
    job_id: str = typer.Argument(..., help="Existing job ID under jobs/"),
    shot_id: str = typer.Option(..., "--shot", help="Shot ID to update (e.g. b03_infograp)"),
    instruction: str = typer.Option(..., "--instruction", help="Plain-English change (primitive, variant, or 'photo of X')"),
    style: str = typer.Option("magnates_dark", help="Theme preset used by job"),
) -> None:
    """Surgically re-render a single shot inside an existing job without rebuilding everything."""
    from src.render.master_composer import reprompt_shot_in_job

    settings = load_settings(theme_name=style)
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    out_mp4, _ = reprompt_shot_in_job(job_dir, shot_id, instruction, settings)
    console.print(f"[bold green]Reprompt Complete![/bold green] Updated {shot_id} -> {out_mp4}")


@app.command("analyze-retention")
def analyze_retention(
    retention_csv: Path = typer.Argument(..., help="Exported YouTube Studio Audience Retention CSV"),
    job_id: str = typer.Argument(..., help="Job ID under jobs/ matching the uploaded video"),
) -> None:
    """Map YouTube Studio retention drops directly to CineForge Shot IDs and 3D primitives."""
    import csv as _csv
    from src.core.schema import SceneGraph

    settings = load_settings()
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    sg = SceneGraph.model_validate_json((job_dir / "01_scene_graph.json").read_text(encoding="utf-8"))
    total_sec = sg.shots[-1].end_ms / 1000.0

    rows: list[tuple[float, float]] = []
    with retention_csv.open(newline="", encoding="utf-8-sig", errors="replace") as fh:
        for r in _csv.reader(fh):
            vals = []
            for cell in r:
                cleaned = cell.strip().replace("%", "").replace(",", "")
                try:
                    vals.append(float(cleaned))
                except ValueError:
                    pass
            if len(vals) >= 2:
                rows.append((vals[0], vals[1]))
    if len(rows) < 4:
        console.print("[red]Need at least 4 numeric (position, retention%) rows in CSV.[/red]")
        raise typer.Exit(code=1)

    xs = [r[0] for r in rows]
    ys = [r[1] for r in rows]
    pct_axis = max(xs) <= 100.5
    hook_end = min((y for x, y in rows if ((x / 100.0 * total_sec) if pct_axis else x) <= 30.0), default=ys[0])
    hook_leak = ys[0] - hook_end
    console.print(f"[bold cyan]Hook Leak (first 30s):[/bold cyan] -{hook_leak:.1f}% ({'Healthy <25%' if hook_leak < 25 else 'Leak >=25% — strengthen Beat 1'})")

    drops = []
    for i in range(1, len(rows)):
        d = ys[i - 1] - ys[i]
        if d > 0.8:
            t_sec = (xs[i - 1] / 100.0 * total_sec) if pct_axis else xs[i - 1]
            drops.append((d, t_sec))
    drops.sort(reverse=True)
    for d, t_sec in drops[:5]:
        ms = int(t_sec * 1000)
        hit = next((s for s in sg.shots if s.start_ms <= ms <= s.end_ms), None)
        shot_info = f"{hit.shot_id} ({hit.primitive.value}: '{hit.narration_text[:60]}...')" if hit else "unknown"
        console.print(f"  [yellow]Cliff -{d:.1f}% at {t_sec:.1f}s[/yellow] -> {shot_info}")


@app.command("test-llm")
def test_llm(
    prompt: str = typer.Option(
        "Return JSON: {\"status\": \"ok\", \"tip\": \"one sentence documentary hook tip\"}",
        help="Quick JSON prompt to verify active free LLM connectivity",
    ),
) -> None:
    """Diagnose Gemini / Groq / OpenRouter / Ollama connectivity and run a live test."""
    from src.agents.llm_client import FreeLLMRouter

    settings = load_settings()
    router = FreeLLMRouter(settings)
    summary = router.active_provider_summary()

    console.print("[bold cyan]CineForge LLM Connectivity Report ($0 Stack):[/bold cyan]")
    console.print(f"  Gemini API Key     : {'[green]SET[/green]' if summary['gemini'] else '[yellow]MISSING[/yellow] (free: https://aistudio.google.com/apikey)'}")
    console.print(f"  Groq API Key       : {'[green]SET[/green]' if summary['groq'] else '[yellow]MISSING[/yellow] (free: https://console.groq.com/keys)'}")
    console.print(f"  OpenRouter API Key : {'[green]SET[/green]' if summary['openrouter'] else '[yellow]MISSING[/yellow]'}")
    console.print(
        f"  Ollama Local Server: {'[green]LIVE[/green]' if summary['ollama_live'] else '[yellow]OFFLINE[/yellow]'} "
        f"(models={summary['ollama_models']} | selected={summary['ollama_selected'] or 'none'} | vision={summary['ollama_vision'] or 'none'})"
    )

    if not router.has_any_key():
        console.print(
            "[yellow]No active LLM backend detected.[/yellow] Start Ollama (`ollama serve`) or paste a free `GEMINI_API_KEY` / `GROQ_API_KEY` into `.env` (copy `.env.example` to `.env`)."
        )
        return

    resp = router.generate_text(prompt, system_instruction="Return concise valid JSON only.")
    if resp:
        console.print(f"[bold green]Live LLM Response:[/bold green] {resp[:240]}")
    else:
        console.print("[red]LLM backend configured/running but returned no response.[/red]")


@app.command("edit-clip")
def edit_clip(
    clip_path: Path = typer.Argument(..., help="Path to raw talking-head video clip (.mp4/.mov)"),
    title: str = typer.Option(..., "--title", help="Video topic / title for B-roll grounding & hook framing"),
    job_id: str = typer.Option("aroll_edit", help="Job folder name under jobs/"),
    format: str = typer.Option("short_form", "--format", help="Output format: short_form | long_form"),
    style: str = typer.Option("magnates_dark", help="Theme preset: magnates_dark | warm_essay | cyber_hud | noir_mystery"),
    export_fb: bool = typer.Option(True, help="Also export 1080x1350 (4:5) Facebook/IG Feed MP4"),
    skip_qa_vision: bool = typer.Option(True, help="Skip Vision LLM QA check"),
) -> None:
    """Edit raw creator talking-head clip (jump cuts, vocal EQ, cutout hook, B-roll, SFX, captions & export)."""
    from src.agents.hook_scorer import generate_thumb_candidates
    from src.agents.qa_critic import audit_rendered_video
    from src.audio.aroll_editor import run_aroll_edit_pipeline
    from src.core.schema import FormatType
    from src.media.packager import build_publish_pack
    from src.render.shot_runner import export_facebook_feed_variant
    from src.render.thumbnail_gen import render_thumbnail_png

    if not clip_path.exists():
        console.print(f"[red]Clip not found:[/red] {clip_path}")
        raise typer.Exit(code=1)

    settings = load_settings(theme_name=style)
    fmt = FormatType.SHORTS if format.strip().lower() in ("short", "shorts", "short_form", "reels") else FormatType.LONG_FORM
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id

    console.print(f"[cyan][1/4] Tightening A-roll speech, cleaning audio & compositing ({style} | {fmt.value})...[/cyan]")
    out_mp4, sg, dossier = run_aroll_edit_pipeline(clip_path, title, job_id, settings, fmt=fmt)

    console.print("[cyan][2/4] Auditing final mix & visual keyframes...[/cyan]")
    qa = audit_rendered_video(out_mp4, job_dir / "05_mix.wav", sg, job_dir, settings, run_vision_llm=not skip_qa_vision)
    console.print(f"QA: passed={qa.passed} | LUFS={qa.integrated_lufs} | TP={qa.true_peak_db} | issues={len(qa.issues)}")

    out_dir = job_dir / "output"
    fb_out = None
    if export_fb:
        console.print("[cyan][3/4] Exporting 1080x1350 (4:5) Facebook/IG Feed variant...[/cyan]")
        fb_out = export_facebook_feed_variant(out_mp4, out_dir / "facebook_feed_1080x1350.mp4", is_vertical_source=(fmt == FormatType.SHORTS))

    console.print("[cyan][4/4] Rendering 1280x720 Thumbnail & Publish Pack...[/cyan]")
    thumb_cands = generate_thumb_candidates(title, "", dossier.entities)
    thumb_words = thumb_cands[0] if thumb_cands else (" ".join(w.upper() for w in title.split()[:3]) or "THE REAL PLAY")
    thumb_png = render_thumbnail_png(sg, thumb_words, out_dir / "thumbnail_1280x720.png", settings, kicker=dossier.domain.replace("_", " "))
    pack_md, pack_data = build_publish_pack(sg, out_dir, dossier=dossier, thumbnail_path=thumb_png)

    console.print(f"[bold green]A-Roll Edit Complete![/bold green] Video={out_mp4}")
    if fb_out:
        console.print(f"Facebook 4:5 Feed={fb_out}")
    console.print(f"Thumbnail={thumb_png} | Pack={pack_md}")


@app.command("portal")
def portal(
    host: str = typer.Option("127.0.0.1", help="Host interface to bind"),
    port: int = typer.Option(8787, help="Port for CineForge Studio Web Portal"),
) -> None:
    """Launch the CineForge Studio Web Portal for browser video upload, job tracking, preview & download."""
    from src.portal.server import run_portal_server

    console.print(f"[bold cyan]Starting CineForge Studio Portal[/bold cyan] -> http://{host}:{port}")
    run_portal_server(host=host, port=port)


if __name__ == "__main__":
    app()
