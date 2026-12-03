"""設定ファイルと各種パスの読み込み"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content"
DATA_DIR = ROOT / "data"
DRAFTS_DIR = ROOT / "drafts"
PUBLIC_DIR = ROOT / "public"
REPORTS_DIR = ROOT / "reports"


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config(root: Path = ROOT) -> dict:
    return load_yaml(root / "config.yaml")


def tz(config: dict) -> ZoneInfo:
    return ZoneInfo(config.get("timezone", "Asia/Tokyo"))


def now(config: dict) -> datetime:
    return datetime.now(tz(config))
