---
name: yt-chapters
description: >-
  Generate and validate YouTube video chapters starting at 00:00 with >=3 sections
  and >=10s minimum per chapter so YouTube always renders them natively.
---

# YouTube Chapters

Generate chapters directly from any CineForge job using `src/media/packager.py` (`build_validated_chapters`), or check `jobs/<job_id>/output/publish_pack.md`.
Always retitle placeholder labels in [config/voice.md](../../../config/voice.md) tone (3–5 words each).
