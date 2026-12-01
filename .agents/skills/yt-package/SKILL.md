---
name: yt-package
description: >-
  Lint and pair YouTube titles and <=3-word thumbnail text cleanly without overlap
  or mobile truncation. Use for packaging reviews, CTR improvements, or thumbnails.
---

# YouTube Title & Thumbnail Packaging

Read [config/voice.md](../../../config/voice.md). Treat Title + Thumbnail text as ONE click unit (never repeat words across them).

## Command
```powershell
.\.venv\Scripts\python.exe -c "from src.agents.hook_scorer import lint_title_and_thumb; print(lint_title_and_thumb('Your Video Title', 'THREE WORDS MAX').model_dump_json(indent=2))"
```

## Rules
- **40 chars** mobile feed cutoff, **60 chars** desktop search cutoff.
- **<= 3 words** on the thumbnail; zero non-stopword duplication with the title.
- Anchor titles with a concrete figure, name, date, or paradox instead of vague adjectives.
