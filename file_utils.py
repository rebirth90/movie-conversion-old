#!/usr/bin/env python3
import logging
import subprocess
from pathlib import Path
from config import BASE_MOVIES_ROOT, BASE_TVSERIES_ROOT

logger = logging.getLogger(__name__)


def linux_mv(source: Path, destination: Path) -> bool:
    """Move file/directory using Linux mv command (atomic on same filesystem)."""
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        logger.info("MOVING: %s -> %s", source, destination)
        subprocess.run(["/bin/mv", "-f", str(source), str(destination)], check=True)
        logger.info("FILE_moved")
        return True
    except subprocess.CalledProcessError as e:
        logger.error("ERROR_mv_subprocess_failed: %s", e)
        return False
    except (FileNotFoundError, PermissionError, OSError) as e:
        logger.error("ERROR_mv_failed: %s: %s", type(e).__name__, e)
        return False
    except Exception as e:
        logger.exception("UNEXPECTED_ERROR_mv")
        return False





def validate_tool_paths() -> bool:
    """Verify all required tools are accessible."""
    from config import FFMPEG_PATH, FFPROBE_PATH, MKVEXTRACT_PATH
    
    tools = {
        "FFmpeg": FFMPEG_PATH,
        "FFprobe": FFPROBE_PATH,
        "MKVExtract": MKVEXTRACT_PATH,
    }
    
    logger.info("VALIDATING_tools")
    missing_tools = []
    
    for tool_name, tool_path in tools.items():
        if not tool_path.exists():
            missing_tools.append(f"{tool_name}: {tool_path}")
            logger.error("MISSING: %s", tool_name)
        else:
            logger.info("FOUND: %s", tool_name)
    
    if missing_tools:
        logger.error("MISSING_REQUIRED_TOOLS")
        return False
    
    logger.info("All_tools_accessible")
    return True





def should_process_path(linux_path: Path) -> bool:
    """
    Validate path is within BASE_MOVIES_ROOT or BASE_TVSERIES_ROOT.
    Reject paths that start with /share/seeding.
    """
    path_str = str(linux_path).strip()
    
    # Reject seeding paths
    if path_str.startswith("/share/seeding"):
        logger.warning("PATH_REJECTED (seeding path): %s", linux_path)
        return False
    
    # Check if it's a TV series path
    if path_str.startswith(str(BASE_TVSERIES_ROOT)):
        logger.info("PATH_ACCEPTED (TV_SERIES): %s", linux_path)
        return True
    
    # Check if it's a movie path
    if path_str.startswith(str(BASE_MOVIES_ROOT)):
        logger.info("PATH_ACCEPTED (MOVIE): %s", linux_path)
        return True
    
    logger.warning("PATH_REJECTED (not in movies or tv-series): %s", linux_path)
    return False
