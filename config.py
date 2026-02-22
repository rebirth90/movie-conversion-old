#!/usr/bin/env python3

"""
Configuration module for movie conversion system.
Centralized settings for paths, tools, and encoding parameters.
"""

from pathlib import Path
from typing import List, Tuple
import logging

# Logging
LOG_DIR = Path("/var/log/conversion")
# New structure
LOG_GENERAL_DIR = LOG_DIR / "general"
LOG_FFMPEG_DIR = LOG_DIR / "ffmpeg"

# Tools
FFMPEG_PATH = Path("/usr/bin/ffmpeg")
FFPROBE_PATH = Path("/usr/bin/ffprobe")
MKVEXTRACT_PATH = Path("/usr/bin/mkvextract")

# Paths
BASE_MOVIES_ROOT = Path("/shared-directory/movies")
BASE_TVSERIES_ROOT = Path("/shared-directory/tv-series")
SHARED_STAGING_DIR = Path("/shared-directory")
CONVERSION_QUEUE_FILE = Path("/share/conversion.txt")
TARGET_TVSERIES_DIR = Path("/share-directory/tv-series")
TARGET_TVSERIES_DIR = Path("/share-directory/tv-series")
TARGET_MOVIES_DIR = Path("/share-directory/movies")

# TMDB API
# Read Access Token for TheMovieDB API to fetch movie metadata (Year, Title)
TMDB_READ_ACCESS_TOKEN = "REDACTED"

# Email Configuration
# SMTP settings for sending failure notifications
EMAIL_SMTP_HOST = "smtp.gmail.com"
EMAIL_SMTP_PORT = 587
EMAIL_SMTP_SSL = False  # Set to True for implicit SSL (usually port 465)
EMAIL_SMTP_USERNAME = "rebirth90@gmail.com"
EMAIL_SMTP_PASSWORD = "REDACTED" # App Password, not main account password
EMAIL_RECIPIENT = "codrut.butnariu@gmail.com"

# VAAPI encoding configuration
VAAPIDEVICE = "/dev/dri/renderD128"
GLOBALQUALITYDEFAULT = 23

# Character replacement rules for Romanian subtitles
REPLACE_RULES: List[Tuple[str, str]] = [
    ("ș", "s"), ("Ș", "S"), ("Ă", "A"), ("Î", "I"), ("î", "i"),
    ("ă", "a"), ("â", "a"), ("Â", "A"), ("Ş", "S"), ("ţ", "t"),
    ("Ț", "T"), ("ş", "s"), ("Ţ", "T"), ("ț", "t"), ("º", "s"),
    ("ª", "S"), ("ã", "a"), ("þ", "t"), ("Þ", "T"),
]

# Valid extensions for files to keep during cleanup
VALID_EXTENSIONS = {'.mp4', '.srt', '.sub', '.ass', '.sup', '.idx'}


def validate_config() -> bool:
    """Validate all configuration at startup."""
    logger = logging.getLogger(__name__)
    errors = []

    # Check log directories (create if missing)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        LOG_GENERAL_DIR.mkdir(parents=True, exist_ok=True)
        LOG_FFMPEG_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        errors.append(f"Cannot create log directories: {e}")

    # Check required paths exist
    for path_name, path in [
        ("BASE_MOVIES_ROOT", BASE_MOVIES_ROOT),
        ("BASE_TVSERIES_ROOT", BASE_TVSERIES_ROOT),
    ]:
        if not path.exists():
            errors.append(f"Missing path {path_name}: {path}")

    # Check tools exist
    for tool_name, tool_path in [
        ("FFmpeg", FFMPEG_PATH),
        ("FFprobe", FFPROBE_PATH),
        ("MKVExtract", MKVEXTRACT_PATH),
    ]:
        if not tool_path.exists():
            errors.append(f"Missing tool {tool_name}: {tool_path}")

    # Check VAAPI device
    if not Path(VAAPIDEVICE).exists():
        errors.append(f"VAAPI device not found: {VAAPIDEVICE}")

    # Validate quality range
    if not 1 <= GLOBALQUALITYDEFAULT <= 51:
        errors.append(f"Invalid quality (must be 1-51): {GLOBALQUALITYDEFAULT}")

    if errors:
        for err in errors:
            logger.error(f"CONFIG_ERROR: {err}")
        return False

    logger.info("CONFIGURATION_VALIDATED_SUCCESSFULLY")
    return True
