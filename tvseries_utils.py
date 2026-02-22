#!/usr/bin/env python3

"""
TV Series utilities for detecting, parsing, and processing TV series paths.
Handles season folder renaming and episode queueing.
"""

import logging
import re
import fcntl
from pathlib import Path
from file_utils import linux_mv
from config import CONVERSION_QUEUE_FILE

logger = logging.getLogger(__name__)

def clean_season_folder_name(season_path: Path):
    """
    Standardize season folder names.
    e.g. "Season.01" -> "Season01"
    
    Returns:
        Path: The path to the (potentially renamed) season directory.
        None: If renaming failed or folder is invalid.
    """
    season_directory_lower = season_path.name.lower()
    season_directory_name = None
    
    match = re.search(r's(\d{2})', season_directory_lower)
    if match:
        season_directory_name = f"Season{match.group(1)}"
    
    # Pattern 2: Season 1, Season 01, Season01
    match = re.search(r'season[\s._-]*(\d+)', season_directory_lower)
    if match:
        season_directory_name = f"Season{match.group(1).zfill(2)}"

    if season_directory_name:
        new_season_path = season_path.parent / season_directory_name
        linux_mv(season_path, new_season_path)
        return new_season_path
    
    return None

def queue_episodes(episode_files: list) -> int:
    """
    Queue all episode files to the conversion queue.
    Returns the number of successfully queued episodes.
    
    Features:
    - Uses file locking for thread safety.
    - Appends a newline if the previous line is missing one.
    - Adds each episode on a new line.
    """
    if not episode_files:
        return 0
    
    queued_count = 0
    try:
        # Use 'a+' mode: append + read capability
        with open(CONVERSION_QUEUE_FILE, 'a+', encoding='utf-8') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            
            # CRITICAL FIX: Check if last line ends with newline
            f.seek(0, 2)  # Seek to end
            pos = f.tell()
            
            if pos > 0:
                # Read last character
                f.seek(max(0, pos - 1))
                last_char = f.read(1)
                
                if last_char != '\n':
                    # Previous line missing newline, add one
                    f.write('\n')
                    logger.debug(f"Added missing newline at position {pos}")
            
            # Now append each episode with newline
            for episode_file in episode_files:
                f.write(f"{str(episode_file)}\n")
                f.flush()
                queued_count += 1
                logger.info(f"QUEUED_EPISODE: {episode_file}")
            
            fcntl.flock(f, fcntl.LOCK_UN)
    
    except (IOError, OSError, PermissionError) as e:
        logger.error(f"ERROR_queueing_episodes: {type(e).__name__}: {e}")
        return queued_count
    except Exception as e:
        logger.exception("UNEXPECTED_ERROR_queueing_episodes")
        return queued_count
    
    logger.info(f"QUEUED_{queued_count}_EPISODES")
    return queued_count


def sanitize_tvseries_name(filename: str) -> str:
    """
    Extract clean episode name from filename.
    Format: "Series.Name.SxxExx"
    
    Strategy:
    1. Look for SxxExx pattern and truncate everything after it.
    2. Fallback: Strip common resolution/codec tags if SxxExx is missing/irregular.
    """
    name_no_ext = Path(filename).stem
    
    # Find SxxExx pattern
    match = re.search(r'(.*?s\d{2}e\d{2})', name_no_ext.lower())
    if match:
        clean_name = name_no_ext[:match.end(1)]
        return clean_name
    
    # Fallback: remove common patterns
    clean_name = re.sub(r'\.(2160p|1080p|720p|480p).*', '', name_no_ext, flags=re.IGNORECASE)
    clean_name = re.sub(r'\.(HDTV|WEB-DL|BluRay|BRRip|x264|x265|HEVC|AAC).*', '', clean_name, flags=re.IGNORECASE)
    
    return clean_name