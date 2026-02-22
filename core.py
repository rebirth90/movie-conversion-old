#!/usr/bin/env python3
import logging
import time
import fcntl
from pathlib import Path
from typing import Optional
from config import (
    CONVERSION_QUEUE_FILE, BASE_MOVIES_ROOT, BASE_TVSERIES_ROOT, LOG_FFMPEG_DIR
)
from file_utils import  should_process_path
from logging_utils import start_job_logging, restore_main_logging
from movie_utils import sanitize_movie_name
from tvseries_utils import sanitize_tvseries_name
from conversion_utils import (
    process_tv_series_file, process_movie_file,
    process_tv_series_directory, process_movie_directory 
)
from email_utils import send_failure_email

logger = logging.getLogger(__name__)

def dequeue_next_job(queue_path: Path) -> Optional[str]:
    """
    Safely remove the first job from the queue file using file locking.
    
    Args:
        queue_path (Path): Path to the text file containing the job queue.
        
    Returns:
        Optional[str]: The path string of the dequeued job, or None if queue is empty/error.
    """
    if not queue_path.exists():
        return None

    try:
        # Open in read+write mode to consume the line
        with open(queue_path, 'r+', encoding='utf-8') as f:
            # Exclusive lock to prevent race conditions with other readers/writers
            fcntl.flock(f, fcntl.LOCK_EX)
            lines = f.readlines()

            # Find first non-empty line
            idx = None
            for i, line in enumerate(lines):
                if line.strip():
                    idx = i
                    break

            if idx is None:
                # Queue is empty (or only empty lines)
                f.seek(0)
                f.truncate()
                f.flush()
                fcntl.flock(f, fcntl.LOCK_UN)
                return None

            job_path = lines[idx].strip()

            # Rewrite the file without the consumed line
            remaining = lines[:idx] + lines[idx+1:]
            f.seek(0)
            f.writelines(remaining)
            f.truncate()
            f.flush()
            
            # Release lock
            fcntl.flock(f, fcntl.LOCK_UN)

            return job_path

    except (IOError, OSError, PermissionError) as e:
        logger.error(f"ERROR_dequeue: {type(e).__name__}: {e}")
        return None
    except Exception as e:
        logger.exception("UNEXPECTED_ERROR_dequeue")
        return None
    
def queue_worker_loop(poll_interval: int = 60) -> None:
    logger.info("="*80)
    logger.info("QUEUE WORKER STARTED")
    logger.info(f"Queue_file: {CONVERSION_QUEUE_FILE}")
    logger.info(f"Poll_interval: {poll_interval}s")
    logger.info("="*80)

    while True:
        try:
            job_path_str = dequeue_next_job(CONVERSION_QUEUE_FILE)

            if job_path_str:
                logger.info(f"DEQUEUED_JOB: {job_path_str}")
                job_path = Path(job_path_str)

                # ===== SAFEGUARD: REJECT SEEDING PATHS =====
                if not should_process_path(job_path):
                    logger.error("🚫 JOB_REJECTED: Path validation failed")
                    continue
                # ===== END SAFEGUARD =====

                # Step 1: Determine type based on root path
                # Convert both to string for prefix checking to be safe, 
                # although Path objects might work with is_relative_to in newer python,
                # startswith on string is robust for this specific instruction.
                
                # Careful: config.py defines them as Path objects.
                # user said: "if the path start with BASE_TVSERIES_ROOT"
                
                job_path_abs_str = str(job_path.absolute())
                movies_root_str = str(BASE_MOVIES_ROOT)
                tvseries_root_str = str(BASE_TVSERIES_ROOT)
                
                is_movie = job_path_abs_str.startswith(movies_root_str)
                is_tvseries = job_path_abs_str.startswith(tvseries_root_str)
                
                is_directory = job_path.is_dir()
                is_file = job_path.is_file()

                # Determine log name
                log_name = job_path.name
                if is_movie:
                    try:
                        log_name = sanitize_movie_name(job_path.stem)
                    except Exception:
                        log_name = job_path.stem # Fallback
                elif is_tvseries:
                    # For TV series, try to sanitize if it looks like an episode
                     if is_file:
                        try:
                            clean = sanitize_tvseries_name(job_path.name)
                            if clean:
                                log_name = clean
                        except Exception:
                            pass
                
                # Start per-job logging
                general_log_path = start_job_logging(log_name)
                
                try:
                    if is_file:
                        if is_tvseries:
                            process_tv_series_file(job_path)
                        if is_movie:
                            try:
                                new_movie_dir = process_movie_file(job_path)
                                if new_movie_dir:
                                    job_path = new_movie_dir
                                    is_directory = True
                                else:
                                    # Failed to process/move movie file
                                    logger.error(f"Failed to prepare movie directory for {job_path}")
                                    is_directory = False
                            except Exception as e:
                                logger.error(f"Error processing movie file: {e}")
                                is_directory = False
                                raise e # Re-raise to trigger email notification

                    if is_directory:
                        if is_tvseries:
                            process_tv_series_directory(job_path)
                        if is_movie:
                            process_movie_directory(job_path)
                            
                except Exception as e:
                    logger.exception(f"ERROR_in_job_processing: {e}")
                    
                    # Attempt to send failure email
                    try:
                        attachments = []
                        if general_log_path and general_log_path.exists():
                            attachments.append(general_log_path)
                        
                        # Try to find recent FFmpeg log for this job
                        # Log format: SafeName_Date.log
                        # We search for files starting with the sanitized log_name in LOG_FFMPEG_DIR
                        # and pick the most recent one modified in the last few minutes.
                        if LOG_FFMPEG_DIR.exists():
                            # simple match
                            candidates = list(LOG_FFMPEG_DIR.glob(f"*{log_name}*.log"))
                            if candidates:
                                # Sort by modification time, newest first
                                newest_ffmpeg_log = max(candidates, key=lambda p: p.stat().st_mtime)
                                attachments.append(newest_ffmpeg_log)
                        
                        send_failure_email(
                            subject=f"Conversion Failed for {log_name}",
                            body=f"The conversion job for '{job_path}' failed.\n\nError: {e}\n\nSee attached logs for details.",
                            attachment_paths=attachments
                        )
                    except Exception as email_err:
                        logger.error(f"Failed to send failure email: {email_err}")
                finally:
                    # Restore logging to main file
                    restore_main_logging()

        except KeyboardInterrupt:
            logger.info("WORKER_INTERRUPTED_BY_USER")
            break
        except Exception as e:
            logger.exception("ERROR_in_worker_loop")
            time.sleep(poll_interval)