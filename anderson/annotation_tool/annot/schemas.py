"""Request/response models. AnnotationIn enforces the per-status rules from the spec."""
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .config import MAX_TEXT

Emotion = Literal["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]
Status = Literal["valid", "uncertain", "unusable"]
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def sanitize(s: Optional[str]) -> Optional[str]:
    if s is None:
        return None
    s = _CONTROL.sub("", s).strip()[:MAX_TEXT]
    return s or None


class RatingFields(BaseModel):
    annotator_id: str = Field(min_length=1, max_length=64)
    primary_emotion: Optional[Emotion] = None
    secondary_emotion: Optional[Emotion] = None
    strength: Optional[int] = Field(default=None, ge=1, le=5)
    status: Status
    reason: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("primary_emotion", "secondary_emotion", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if v in ("", "None", "NONE") else v

    @field_validator("reason", "notes")
    @classmethod
    def _sanitize(cls, v):
        return sanitize(v)

    @model_validator(mode="after")
    def _rules(self):
        p, s = self.primary_emotion, self.secondary_emotion
        if s is not None and s == p:
            raise ValueError("secondary_emotion must differ from primary_emotion")
        if s is not None and p is None:
            raise ValueError("secondary_emotion requires a primary_emotion")
        if self.status == "valid":
            if p is None:
                raise ValueError("valid ratings need a primary_emotion")
            if self.strength is None:
                raise ValueError("valid ratings need a strength from 1 to 5")
        elif self.status == "unusable":
            if p is not None or s is not None or self.strength is not None:
                raise ValueError("unusable ratings must leave emotions and strength blank")
            if not self.reason:
                raise ValueError("unusable ratings need a reason")
        return self


class AnnotationIn(RatingFields):
    clip_id: str = Field(min_length=1, max_length=128)


class AnnotationOut(BaseModel):
    annotation_id: str
    clip_id: str
    annotator_id: str
    primary_emotion: Optional[str]
    secondary_emotion: Optional[str]
    strength: Optional[int]
    status: str
    reason: Optional[str]
    notes: Optional[str]
    submitted_at: str
    version: int


class ClipView(BaseModel):
    """What an annotator may see. No debate/side/source/transcript/outcome/model/peers."""
    clip_id: str
    speaker_id: Optional[str]
    duration_sec: Optional[float]
    audio_url: str
    queue_index: int          # 1-based position in this annotator's queue
    assignment_status: str
    n_answers: int = 0        # how many people have answered (no labels)
    goal: int = 2
    my_annotation: Optional[AnnotationOut]


class Progress(BaseModel):
    annotator_id: str
    assigned: int
    complete: int
    skipped: int
    pending: int
    needed: int = 0           # unrated by me and still below the goal


class SkipIn(BaseModel):
    annotator_id: str
    clip_id: str


class LoginIn(BaseModel):
    annotator_id: str


class AnnotatorsIn(BaseModel):
    annotator_ids: list[str] = Field(min_length=1)

    @field_validator("annotator_ids")
    @classmethod
    def _ids(cls, v):
        out = []
        for a in v:
            a = a.strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", a):
                raise ValueError(f"bad annotator id {a!r}; use letters, digits, _ or -")
            out.append(a)
        return out


class AssignIn(BaseModel):
    raters_per_clip: Optional[int] = Field(default=None, ge=1, le=10)
    seed: int = 0


class FlagIn(BaseModel):
    note: Optional[str] = None

    @field_validator("note")
    @classmethod
    def _sanitize(cls, v):
        return sanitize(v)
