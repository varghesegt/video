---
name: yt-viral
description: >-
  Find niche outlier videos ranked by multiple over each channel's own median views
  and classify winning title formulas against config/hooks_documentary.json.
---

# Niche Outlier Engine

Collect at least 4 videos per channel into JSON (`[{"channel":"...","title":"...","views":412000,"url":"..."}]`, e.g. from public `yt-dlp --flat-playlist -J` listings — never scrape logged-in sessions), then run:

```powershell
.\.venv\Scripts\python.exe .agents\skills\yt-viral\scripts\swipe.py collected.json --min 2.0
```
