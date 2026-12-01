---
name: yt-retention
description: >-
  Diagnose YouTube Studio audience-retention CSV exports against CineForge Shot IDs
  to pinpoint Hook Leaks, Cliff drop lines, and middle pacing Slide.
---

# Audience Retention Triage

Run Studio CSV exports directly against the rendered job's timeline:

```powershell
.\.venv\Scripts\python.exe -m src.cli analyze-retention path\to\retention.csv <job_id>
```

## Diagnostics
- **Hook Leak (>25% loss in first 30s):** Rewrite Beat 1 via `yt-script` and `reprompt` / re-render Beat 1.
- **Cliff (>0.8% sudden drop):** Use `reprompt <job_id> --shot <shot_id> --instruction "..."` to upgrade visual variety on the flagged beat.
- **Slide:** Tighten pause lengths and split long beats faster.
