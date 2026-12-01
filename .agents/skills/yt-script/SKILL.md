---
name: yt-script
description: >-
  Refine a video title + draft script into a high-retention documentary or Short
  with 5 competing hooks scored deterministically across 28 formulas. Use when
  refining scripts, testing openings, or running CineForge Script Surgeon.
---

# YouTube & Documentary Script Surgeon

Follow [config/voice.md](../../../config/voice.md) strictly. Never invent unverified statistics or dates.

## Workflow
1. Read `config/voice.md` and `config/hooks_documentary.json`.
2. Score candidate openings using CineForge's documentary scorer:
   ```powershell
   .\.venv\Scripts\python.exe -c "from src.agents.hook_scorer import score_hook; print(score_hook('YOUR HOOK HERE', title='YOUR TITLE').model_dump_json(indent=2))"
   ```
3. Run the automated Script Surgeon + 3D visual production pipeline:
   ```powershell
   .\.venv\Scripts\python.exe -m src.cli produce --title "Your Title" --script "path\to\script.txt" --format long_form --job-id my_video
   ```
4. Hand back the top 2 scored hooks, refined beat list, and retention edit summary.
