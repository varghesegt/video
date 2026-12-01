---
name: yt-shorts
description: >-
  Produce standalone 9:16 vertical Shorts and Instagram Reels with strong 2s hooks,
  rapid 2-3.5s visual shifts, pill captions, and loopable closing lines.
---

# Shorts & Instagram Reels Director

Follow [config/voice.md](../../../config/voice.md). A vertical video must survive with zero context from a longer video:
1. Run `.\.venv\Scripts\python.exe -m src.cli produce --title "..." --script "..." --format short_form --job-id <id> --export-fb`.
2. Verify Beat 1 hook verdict via `hook_scorer.py` (`>= 65`), distinct on-screen kicker vs spoken line, and safe-zone caption margins.
