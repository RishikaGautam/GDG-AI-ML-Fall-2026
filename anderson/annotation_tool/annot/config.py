"""Shared constants and runtime settings.

EMOTIONS matches tyler/data.py so labels.csv p_* columns line up with the CREMA-D model.
"""
import os
from dataclasses import dataclass
from pathlib import Path

EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]
EMOTION_NAMES = {
    "ANG": "Anger", "DIS": "Disgust", "FEA": "Fear",
    "HAP": "Happiness", "NEU": "Neutral", "SAD": "Sadness",
}
STRENGTH_ANCHORS = {
    1: "Very difficult to understand; frequent severe delivery disruptions",
    2: "Noticeably unclear, rushed, mumbled, or hesitant",
    3: "Mostly understandable with adequate, uneven delivery",
    4: "Clear, appropriately paced, controlled, and fluent",
    5: "Exceptionally intelligible, well-articulated, and consistently controlled",
}
STATUSES = ["valid", "uncertain", "unusable"]
MAX_TEXT = 1000
STRENGTH_SPREAD_REVIEW = 2  # max - min strength >= this -> agreement_flag=review


@dataclass(frozen=True)
class Settings:
    db_path: Path
    data_dir: Path            # audio_path in clips.csv is resolved relative to this
    admin_token: str | None   # if set, admin/export endpoints need X-Admin-Token
    raters_per_clip: int = 2
    show_speaker_id: bool = False
    auth_required: bool = False   # True in production: sign in with a personal access code
    max_upload_mb: int = 2048
    run_jobs_inline: bool = False  # tests: process recordings synchronously


def settings_from_env() -> Settings:
    here = Path(__file__).resolve().parent.parent
    return Settings(
        db_path=Path(os.environ.get("ANNOT_DB", here / "annotations.db")),
        data_dir=Path(os.environ.get("ANNOT_DATA_DIR", here / "data")).resolve(),
        admin_token=os.environ.get("ANNOT_ADMIN_TOKEN") or None,
        raters_per_clip=int(os.environ.get("ANNOT_RATERS_PER_CLIP", "2")),
        show_speaker_id=os.environ.get("ANNOT_SHOW_SPEAKER", "0") == "1",
        auth_required=os.environ.get("ANNOT_AUTH", "1") != "0",
        max_upload_mb=int(os.environ.get("ANNOT_MAX_UPLOAD_MB", "2048")),
    )
