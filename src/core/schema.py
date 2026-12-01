"""Strict Pydantic models for the CineForge 3D Scene Graph DSL and QA schemas."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class PrimitiveType(str, Enum):
    CHAPTER_CARD = "ChapterCard3D"
    DEPTH_PARALLAX = "DepthParallax3D"
    DOCUMENT_HIGHLIGHT = "DocumentHighlight3D"
    CHART_ORBIT = "ChartOrbit3D"
    MAP_FLYOVER = "MapFlyover3D"
    BROLL_HUD = "BrollHUDComposite"
    KINETIC_QUOTE = "KineticQuote3D"
    SPLIT_COMPARISON = "SplitComparison3D"
    TIMELINE_TRACK = "TimelineTrack3D"
    NETWORK_NODES = "NetworkNodes3D"
    SPOTLIGHT_STAT = "SpotlightStat3D"
    PHOTO_MONTAGE = "PhotoMontage3D"
    INFOGRAPHIC_BOARD = "InfographicBoard3D"
    NEWSPAPER_BRIEF = "NewspaperBrief3D"
    SCENE_DIAGRAM = "SceneDiagram3D"
    AROLL_CUTOUT_HOOK = "ARollCutoutHook"
    AROLL_PUNCH_HUD = "ARollPunchHUD"


class CameraPreset(str, Enum):
    DOLLY_IN = "dolly_in"
    DOLLY_OUT = "dolly_out"
    ORBIT_LEFT = "orbit_left"
    ORBIT_RIGHT = "orbit_right"
    WHIP_ZOOM = "whip_zoom"
    HANDHELD_DRIFT = "handheld_drift"
    STATIC_TILT = "static_tilt"


class FormatType(str, Enum):
    LONG_FORM = "long_form"
    SHORTS = "shorts"
    FACEBOOK_FEED = "facebook_feed"


class WordTimestamp(BaseModel):
    word: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_order(self) -> "WordTimestamp":
        if self.end_ms < self.start_ms:
            raise ValueError(f"Word '{self.word}' has end_ms < start_ms")
        return self


TransitionLiteral = Literal[
    "cut",
    "cross_dissolve",
    "whip_pan",
    "j_cut",
    "zoom_burst",
    "flash_cut",
    "iris_wipe",
    "slide_up",
    "glitch_split",
]

CaptionStyleLiteral = Literal["pill_pop", "marker_sweep", "kinetic_lift", "crisis_shake"]


class CaptionBurst(BaseModel):
    text: str = Field(min_length=1, max_length=96)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    highlight_words: list[str] = Field(default_factory=list)
    icon_name: str | None = None
    word_spans: list[WordTimestamp] = Field(default_factory=list)
    style: CaptionStyleLiteral = "pill_pop"
    word_colors: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_burst(self) -> "CaptionBurst":
        if self.end_ms <= self.start_ms:
            raise ValueError("CaptionBurst end_ms must exceed start_ms")
        return self


class SfxCue(BaseModel):
    name: str
    at_ms: int = Field(ge=0)
    gain_db: float = Field(default=-9.0, ge=-36.0, le=0.0)


class MusicCue(BaseModel):
    mood: Literal["mystery", "momentum", "crisis", "resolution"]
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    track_path: str | None = None


class SceneNode(BaseModel):
    shot_id: str = Field(min_length=1)
    primitive: PrimitiveType
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    camera: CameraPreset = CameraPreset.DOLLY_IN
    transition_in: TransitionLiteral = "cut"
    hud_lane: Literal["none", "left", "right", "top", "center"] = "none"
    accent_color: str = "#F5A623"
    params: dict[str, Any] = Field(default_factory=dict)
    captions: list[CaptionBurst] = Field(default_factory=list)
    sfx: list[SfxCue] = Field(default_factory=list)
    narration_text: str = ""
    asset_query: str | None = None
    sfx_word: str | None = None
    speech_speed: float = 1.0
    visual_signature: str | None = None

    @model_validator(mode="after")
    def _validate_timing_and_params(self) -> "SceneNode":
        if self.end_ms <= self.start_ms:
            raise ValueError(f"Shot {self.shot_id}: end_ms must be greater than start_ms")
        duration_ms = self.end_ms - self.start_ms
        if duration_ms < 1000:
            raise ValueError(f"Shot {self.shot_id}: duration {duration_ms}ms is shorter than 1000ms")

        if self.primitive == PrimitiveType.KINETIC_QUOTE:
            phrase = str(self.params.get("phrase", "")).strip()
            if len(phrase) > 120:
                raise ValueError(f"Shot {self.shot_id}: KineticQuote3D phrase exceeds 120 chars")

        if self.primitive == PrimitiveType.CHAPTER_CARD:
            title = str(self.params.get("title", "")).strip()
            if len(title) > 72:
                raise ValueError(f"Shot {self.shot_id}: ChapterCard3D title exceeds 72 chars")

        return self


class SceneGraph(BaseModel):
    job_id: str
    title: str
    format: FormatType = FormatType.LONG_FORM
    fps: int = 60
    width: int = 1920
    height: int = 1080
    theme: str = "magnates_dark"
    shots: list[SceneNode] = Field(min_length=1)
    music_cues: list[MusicCue] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_timeline(self) -> "SceneGraph":
        prev_end = -1
        for shot in self.shots:
            if shot.start_ms < prev_end:
                raise ValueError(
                    f"Shot {shot.shot_id} starts at {shot.start_ms}ms before previous shot ended at {prev_end}ms"
                )
            prev_end = shot.end_ms
        return self


class QAIssue(BaseModel):
    shot_id: str | None = None
    severity: Literal["warning", "fatal"]
    category: Literal["audio", "caption_overlap", "visual_clip", "empty_frame", "timing"]
    message: str
    suggested_patch: dict[str, Any] = Field(default_factory=dict)


class QAReport(BaseModel):
    job_id: str
    passed: bool
    integrated_lufs: float | None = None
    true_peak_db: float | None = None
    issues: list[QAIssue] = Field(default_factory=list)
