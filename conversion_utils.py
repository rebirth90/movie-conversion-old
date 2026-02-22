#!/usr/bin/env python3
import logging
import subprocess
import os
from os import R_OK, W_OK
from pathlib import Path
from typing import Optional, Tuple
from config import FFMPEG_PATH
from encoding_utils import execute_process, build_vaapi_command
from movie_utils import (cleanup_movie_directory, get_largest_movie_file, sanitize_movie_name)
from file_utils import linux_mv
from subtitle_utils import (
    get_first_subtitle_found, process_subtitle
)
from tvseries_utils import (
    queue_episodes, sanitize_tvseries_name, 
    clean_season_folder_name
)

logger = logging.getLogger(__name__)
target_root = Path("/share")



def validate_target_root() -> bool:
    if not target_root.exists():
        logger.error(f"Target root does not exist: {target_root}")
        return False
    if not os.access(target_root, W_OK):
        logger.error(f"Target root is not writable: {target_root}")
        return False
    return True



def process_video(job_path: Path, cleaned_video_name: str) -> Optional[Path]:
    """
    Convert video file using VAAPI hardware acceleration.
    
    Args:
        job_path (Path): Path to the source video file.
        cleaned_video_name (str): Desired base name for the output file (e.g. "Movie.Name.2023").
        
    Returns:
        Optional[Path]: Path to the final converted .mp4 file, or None if conversion failed.
        
    Flow:
    1. Define temp and final file paths.
    2. Build FFmpeg command with VAAPI filters.
    3. Execute FFmpeg.
    4. Move temp file to final location if successful.
    5. Cleanup temp files on failure.
    """
    output_dir = job_path.parent
    temp_file = output_dir / f"{cleaned_video_name}_temp.mp4"
    final_file = output_dir / f"{cleaned_video_name}.mp4"
    
    attempts = [
        {"bf": 2, "extra_hw_frames": 32, "desc": "Standard"},
        {"bf": 2, "extra_hw_frames": 8, "desc": "Low Memory"},
        {"bf": 0, "extra_hw_frames": 2, "desc": "Safe Mode"}
    ]

    for i, attempt in enumerate(attempts):
        logger.info(f"ATTEMPT {i+1}/3: {attempt['desc']} (BF={attempt['bf']}, Frames={attempt['extra_hw_frames']})")
        
        vaapi_args, _ = build_vaapi_command(
            job_path, 
            temp_file, 
            bf=attempt["bf"], 
            extra_hw_frames=attempt["extra_hw_frames"]
        )
        
        process = execute_process(FFMPEG_PATH, vaapi_args, cleaned_video_name, wait_for_completion=True)

        if process and process.returncode == 0 and temp_file.exists():
            logger.info(f"SUCCESS on attempt {i+1}")
            break
        
        logger.warning(f"Attempt {i+1} FAILED.")
        if temp_file.exists():
             temp_file.unlink() # Clean up failed attempt
    else:
        # Loop finished without success
        logger.error("ALL VAAPI encode attempts FAILED")
        return None

    if not linux_mv(temp_file, final_file):
        logger.error("Failed to move temp output to final")
        if temp_file.exists():
             logger.info(f"DELETING temp file: {temp_file}")
             temp_file.unlink()
        return None

    # Inline verification
    if not (final_file.exists() and final_file.stat().st_size > 0):
        logger.error(f"Corrupted output file: {final_file}")
        if final_file.exists():
            logger.info(f"DELETING corrupted file: {final_file}")
            final_file.unlink()
        return None

    return final_file

def process_subtitle_and_video(job_path: Path, cleaned_video_name: str) -> Tuple[Optional[Path], Optional[Path]]:
    """
    Orchestrate processing of both subtitle and video.
    
    1. Extracts/Converts subtitle first (so it's ready).
    2. Converts video.
    
    Returns:
        Tuple[Optional[Path], Optional[Path]]: (subtitle_path, video_path). 
        Both are None if video conversion fails (primary failure).
        Subtitle can be None if missing, which is a warning but not a critical failure.
    """
    subtitle_file = process_subtitle(job_path, cleaned_video_name)

    if not subtitle_file:
        logger.warning("Failed to find or extract the subtitle - proceeding with VIDEO ONLY")
    
    converted_movie_file = process_video(job_path, cleaned_video_name)

    if not converted_movie_file: 
        logger.warning("Failed to convert the video")
        return None, None
    
    return subtitle_file, converted_movie_file

def process_tv_series_file(job_path: Path) -> None:
    """
    Process a single TV episode file.
    
    Steps:
    1. Validate input and target accessibility.
    2. Sanitize episode name (e.g. "Series.S01E01").
    3. Determine target season directory.
    4. Convert video and process subtitle.
    5. Clean up original file.
    6. Move converted files to target directory.
    7. Remove empty source directories.
    """
    if not job_path.exists():
        logger.error(f"Input file missing: {job_path}")
        return

    if not os.access(job_path, R_OK):
        logger.error(f"Input file not readable: {job_path}")
        return

    if not validate_target_root():
        return

    try:
        episode_name = sanitize_tvseries_name(job_path.name)
        season_path = job_path.parent
        new_season_path = target_root / season_path.relative_to("/shared-directory")
        series_path = season_path.parent
    except ValueError as e:
        logger.error(f"Path structure error: {e}")
        return
    
    subtitle_file, converted_movie_file = process_subtitle_and_video(job_path, episode_name)
    if converted_movie_file:
        logger.info(f"DELETING_ORIGINAL_EPISODE: {job_path.name}")
        try:
            if job_path.exists():
                job_path.unlink()
                logger.info(f"Original episode deleted: {job_path.name}")
        except Exception as e:
            logger.error(f"Failed to delete original episode: {e}")

        try:
            new_season_path.mkdir(parents=True, exist_ok=True)
            linux_mv(converted_movie_file, target_root / converted_movie_file.relative_to("/shared-directory"))
            if subtitle_file:
                linux_mv(subtitle_file, target_root / subtitle_file.relative_to("/shared-directory"))
                # Also move .idx if it exists (for .sub files)
                if subtitle_file.suffix.lower() == '.sub':
                     idx_file = subtitle_file.with_suffix('.idx')
                     if idx_file.exists():
                         linux_mv(idx_file, target_root / idx_file.relative_to("/shared-directory"))
            
            # OPTIMIZED CLEANUP: Check if season folder is empty
            if not any(season_path.iterdir()):
                logger.info(f"Season folder empty, removing: {season_path}")
                season_path.rmdir()
                
                # Check if series folder is empty (optional, but good hygiene)
                if not any(series_path.iterdir()):
                     logger.info(f"Series folder empty, removing: {series_path}")
                     series_path.rmdir()

        except (ValueError, subprocess.CalledProcessError) as e:
            logger.error(f"Failed to move files: {e}")
            raise e # Re-raise to trigger email notification
    else:
        logger.error("Episode processing failed")
        raise RuntimeError(f"Episode conversion failed for {job_path.name}")

def process_tv_series_directory(job_path: Path) -> None:
    """
    Process a season directory.
    
    1. Renames season folder to standard "SeasonX" format using `clean_season_folder_name`.
    2. Scans for video files.
    3. Queues each episode individually to `conversion.txt` so they can be processed by `process_tv_series_file`.
    """
    season_path = clean_season_folder_name(job_path)  
    video_extensions = {'.mkv', '.mp4', '.avi', '.m4v'}
    episode_files = []

    if season_path:
        if not validate_target_root():
             return

        try:
            new_season_path = target_root / season_path.relative_to("/shared-directory")
            new_season_path.mkdir(parents=True, exist_ok=True)
        except ValueError as e:
            logger.error(f"Path structure error: {e}")
            return
       
        for file_path in season_path.iterdir():
            if file_path.is_file() and file_path.suffix.lower() in video_extensions:
                episode_files.append(file_path)

        episode_files.sort()
        queued_count = queue_episodes(episode_files)
        logger.info(f"Queued {queued_count} episodes from season folder")

def process_movie_file(job_path: Path) -> Optional[Path]:
    """
    Process a single movie file.
    
    Strategy:
    1. Create a parent folder matching the movie name (if not already present).
    2. Move the movie file and any subtitles into this folder.
    3. Return the path to the new directory.
    
    This effectively converts a "loose file" job into a "directory" job, 
    which is then handled by `process_movie_directory` in the next loop cycle or step.
    """
    if not job_path.exists():
        logger.error(f"Input file missing: {job_path}")
        return
    
    if not validate_target_root():
        return

    # Check if the parent directory already matches the movie name
    # This prevents creating nested folders (e.g. Movie/Movie/Movie.mkv)
    try:
        parent_dir = job_path.parent
        # Case 1: Exact match (common in scene releases)
        if parent_dir.name == job_path.stem:
            logger.info(f"File is already in correctly named folder (Exact Match): {parent_dir}")
            # If we return the parent, core.py will process this directory next
            # We don't need to move the file, it's already there
            return parent_dir
        
        # Case 2: Sanitized match (e.g. "Name (Year)" folder vs "Name.Year..." file)
        # Using sanitize_movie_name to strip quality tags and separators
        if sanitize_movie_name(parent_dir.name) == sanitize_movie_name(job_path.stem):
             logger.info(f"File is already in correctly named folder (Sanitized Match): {parent_dir}")
             return parent_dir
             
    except Exception as e:
        logger.warning(f"Error checking parent directory match, proceeding with default behavior: {e}")

    try:
        movie_dir = job_path.parent / job_path.stem
        movie_dir.mkdir(exist_ok=True)
    except OSError as e:
        logger.error(f"Failed to create movie directory: {e}")
        return
    subtitle_file = get_first_subtitle_found(job_path)
    linux_mv(job_path, movie_dir)

    if subtitle_file:
        linux_mv(subtitle_file, movie_dir)
        # Also move .idx if it exists (for .sub files)
        if subtitle_file.suffix.lower() == '.sub':
            idx_file = subtitle_file.with_suffix('.idx')
            if idx_file.exists():
                logger.info(f"Moving companion .idx file: {idx_file.name}")
                linux_mv(idx_file, movie_dir)
    
    return movie_dir

def process_movie_directory(job_path: Path) -> None:
    """
    Process a movie directory.
    
    Steps:
    1. Sanitize directory name (Name.Year).
    2. Rename local directory.
    3. Check if target directory already exists (Overwrite Protection).
    4. Find largest video file (Feature).
    5. Convert video and subtitles.
    6. Run cleanup (delete non-essentials).
    7. Move completed directory to target root.
    """
    if not job_path.exists() or not job_path.is_dir():
        logger.error(f"Input directory missing or invalid: {job_path}")
        return

    if not validate_target_root():
        return

    try:
        sanitized_movie_name = sanitize_movie_name(job_path.stem)
        renamed_dir = job_path.parent / sanitized_movie_name
    except Exception as e:
        logger.error(f"Error sanitizing movie name: {e}")
        return

    # Check if directory is already named correctly
    if job_path.resolve() != renamed_dir.resolve():
        linux_mv(job_path, renamed_dir)
    else:
        logger.info(f"Directory already named correctly: {job_path}")

    # ===== NEW SAFEGUARD: Check if target directory already exists =====
    try:
        dest_path = target_root / renamed_dir.relative_to("/shared-directory")
        if dest_path.exists():
             logger.warning(f"TARGET_EXISTS: Skipping conversion. Directory already exists at {dest_path}")
             return
    except ValueError as e:
        logger.error(f"Path structure error during target check: {e}")
        return
    # =================================================================

    biggest_file = get_largest_movie_file(renamed_dir)
    
    if biggest_file:
        result = process_subtitle_and_video(biggest_file, sanitized_movie_name)
        
        # SAFEGUARD: Only run cleanup if conversion was successful (video path is not None)
        # process_subtitle_and_video returns (subtitle_path, video_path) or (None, None)
        if result and result[1]:
            cleanup_movie_directory(renamed_dir)
            try:
                dest_path = target_root / renamed_dir.relative_to("/shared-directory")
                # Ensure parent exists? core.py didn't do it for movies explicitly here beyond target_root, 
                # but let's assume standard flow.
                # Actually, shutil.move/linux_mv handles it usually or we might need mkdir if parent structure is complex.
                # But relative_to is the key risk.
                linux_mv(renamed_dir, dest_path)
            except ValueError as e:
                logger.error(f"Path structure error for final move: {e}")
                raise e
            except Exception as e:
                logger.error(f"Failed to move final movie directory: {e}")
                raise e
        else:
            # Conversion failed (result[1] is None)
            logger.error(f"Conversion failed for {biggest_file.name}")
            raise RuntimeError(f"Video conversion failed for {biggest_file.name}")
    else:
        logger.error(f"No valid video file found in {renamed_dir}")
        raise FileNotFoundError(f"No valid video file found in {renamed_dir}")