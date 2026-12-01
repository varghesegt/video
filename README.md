# CineForge — \$0 MagnatesMedia 3D Documentary & Shorts Engine

Automated \$0 video production pipeline tuned for **16 GB RAM + NVIDIA RTX 3050 Laptop GPU (4 GB VRAM)**, producing **2560×1440 (60fps HEVC NVENC)** YouTube documentaries and **1080×1920 (60fps H.264 NVENC)** Shorts/Reels from a single prompt with zero raw footage.

## Quick Start

1. **Verify hardware & runtimes:**
   ```powershell
   .\.venv\Scripts\python.exe -m src.cli doctor
   ```

2. **Add free API keys (optional for smoke tests, recommended for full AI scripting & B-roll):**
   Copy `.env.example` to `.env` and fill in your free-tier keys:
   - `GEMINI_API_KEY` (Google AI Studio — free tier)
   - `PEXELS_API_KEY` & `PIXABAY_API_KEY` (atmospheric dark B-roll)
   - `FREESOUND_API_KEY` (strictly filtered to `CC0` SFX)
   - *(Optional)* `GROQ_API_KEY` or `OPENROUTER_API_KEY`

3. **(Recommended) Add royalty-free background tracks:**
   Drop dark cinematic tracks from **YouTube Audio Library** into `assets/music/`. CineForge automatically indexes BPM and musical beats via `librosa`.

4. **Generate Long-Form + Shorts/Reels from any topic (`--style auto` selects the best theme, voice, music & pacing automatically):**
   ```powershell
   .\.venv\Scripts\python.exe -m src.cli generate "How Quantum Computers Work" --job-id quantum_01 --duration-sec 120 --num-shorts 2
   ```
   Or force a specific style preset (`magnates_dark`, `warm_essay`, `cyber_hud`, `noir_mystery`):
   - **Warm Editorial Essay (`warm_essay`):**
     ```powershell
     .\.venv\Scripts\python.exe -m src.cli generate "Why Your Brain Procrastinates Even When You Care" --style warm_essay --job-id procrastinate_01 --duration-sec 180 --num-shorts 2
     ```
   - **Dark Corporate Documentary (`magnates_dark`):**
     ```powershell
     .\.venv\Scripts\python.exe -m src.cli generate "How Enron Hid Billions" --style magnates_dark --job-id enron_01 --duration-sec 120 --num-shorts 2
     ```

## Output Layout
- `jobs/<job_id>/output/master_1440p.mp4` — 2560×1440 60fps HEVC NVENC documentary (`-14 LUFS`)
- `jobs/<job_id>/output/shorts/short_01_1080x1920.mp4` — 1080×1920 60fps H.264 NVENC Reel/Short with safe-zone kinetic captions
- `jobs/<job_id>/qa_report.json` — Automated loudness, frame integrity, and Vision QA audit
