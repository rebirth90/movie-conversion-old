#!/usr/bin/env python3

"""
Video encoding utilities for VAAPI HEVC encoding.
OPTIMIZED FOR: Intel UHD 630 (Gen9.5) - 2 WORKER CONFIGURATION
"""

import logging
import subprocess
import json

from pathlib import Path
from typing import List, Tuple, Optional
from config import FFPROBE_PATH, VAAPIDEVICE, GLOBALQUALITYDEFAULT

logger = logging.getLogger(__name__)

# --- HARDWARE CONFIGURATION ---
# 8 Frames is the "Safe Mode" buffer for running 2 WORKERS.
# 1 Worker could use 32, but 2 Workers need to share the 1GB VRAM.
EXTRA_HW_FRAMES = 32 

# Denoise: 0 = Fastest/Safe (Required for 2 Workers on Gen9.5)
DENOISE_LEVEL = 0      

def execute_process(file_path: Path, args: List[str], movie_name: str, wait_for_completion: bool = True) -> Optional[subprocess.Popen]:
    """Execute a subprocess (typically ffmpeg)."""
    from logging_utils import get_process_log_file
    from datetime import datetime

    process_log_file = get_process_log_file(movie_name)
    logger.info("PROCESS_EXECUTION_STARTED: ffmpeg VAAPI encode")

    try:
        str_args = [str(arg) for arg in args]
        command_parts = [str(file_path)] + str_args

        with open(process_log_file, 'w', encoding='utf-8') as log_file:
            log_file.write(f"Start: {datetime.now()}\nCommand: {' '.join(command_parts)}\n" + "-"*80 + "\n")
            log_file.flush()

            process = subprocess.Popen(
                command_parts,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                universal_newlines=True,
                bufsize=1
            )

            if wait_for_completion:
                process.wait()
                return process
            return process

    except Exception as e:
        logger.error(f"ERROR: {e}")
        return None

def get_stream_info(movie_file: Path) -> dict:
    """Get video stream info including profile and pixel format."""
    try:
        cmd = [
            str(FFPROBE_PATH), "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,profile,width,height,pix_fmt",
            "-of", "json",
            str(movie_file),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        return data["streams"][0]
    except Exception:
        return {}

def get_audio_streams(movie_file: Path) -> List[dict]:
    """Return list of all audio streams."""
    try:
        result = subprocess.run([
            str(FFPROBE_PATH), "-v", "error", "-select_streams", "a",
            "-show_entries", "stream=index,codec_name,channels,tags=language",
            "-of", "json",
            str(movie_file)
        ], capture_output=True, text=True)
        data = json.loads(result.stdout)
        return [{"index": s.get("index"), "channels": s.get("channels", 2), "lang": s.get("tags", {}).get("language", "und")} for s in data.get("streams", [])]
    except Exception:
        return [{"index": 1, "channels": 2, "lang": "und"}]

def is_hw_decode_supported(stream_info: dict) -> bool:
    """Check if Intel UHD 630 supports decoding this file."""
    codec = stream_info.get("codec_name", "").lower()
    profile = str(stream_info.get("profile", "")).lower()
    pix_fmt = stream_info.get("pix_fmt", "").lower()

    # Intel Gen9.5 HW Decode Support Logic
    if codec == 'av1': return False
    if codec == 'hevc': return True 
    if codec == 'vp9': return True
    if codec == 'h264':
        # Hardware decode on Gen9.5 (UHD 630) only supports 4:2:0 8-bit.
        # It does NOT support 10-bit ("high 10") or 4:4:4 / 4:2:2 chroma subsampling.
        if "high 10" in profile or "10" in pix_fmt: return False
        if "444" in pix_fmt or "422" in pix_fmt: return False
        return True
    if codec in ['mpeg2video', 'vc1', 'vp8']: return True

    return False

def build_vaapi_command(movie_file: Path, output_file: Path, bf: int = 2, extra_hw_frames: int = 32) -> Tuple[List[str], Path]:
    video_info = get_stream_info(movie_file)
    w = int(video_info.get("width", 1920))
    h = int(video_info.get("height", 1080))
    pix_fmt = video_info.get("pix_fmt", "")

    use_hw_decode = is_hw_decode_supported(video_info)

    # ALIGNMENT FIXED:
    # If the video is smaller than 1080p (e.g. 1916x800), we MUST use Software Decode.
    # Why? Because VAAPI (Hardware Decode) does not have a native "pad" filter.
    # We must fall back to CPU decode so we can use the software "pad" filter
    # to make the video exactly 1920x1080 before uploading to GPU.
    if use_hw_decode and (w < 1920 or h < 1080):
        logger.info(f"ALIGNMENT CORRECTION: Resolution {w}x{h} requires padding. FALLING BACK TO SOFT DECODE.")
        use_hw_decode = False
    
    # 10-bit Pipeline Config
    if "10" in pix_fmt or "p010" in pix_fmt:
        hw_format = "p010le"
        enc_profile = "main10"
    else:
        hw_format = "nv12"
        enc_profile = "main"

    cmd = []
    
    # --- INPUT ---
    if use_hw_decode:
        logger.info(f"PIPELINE: FULL GPU (Hardware Decode -> Hybrid Encode) [BF={bf}, Frames={extra_hw_frames}]")
        cmd.extend([
            "-hwaccel", "vaapi",
            "-hwaccel_device", VAAPIDEVICE,
            "-hwaccel_output_format", "vaapi", 
            "-extra_hw_frames", str(extra_hw_frames)
        ])
    else:
        logger.info(f"PIPELINE: HYBRID (Software Decode -> Hybrid Encode) [BF={bf}]")

    cmd.extend([
        "-i", str(movie_file),
        "-map", "0:v:0",
        "-map_chapters", "-1",
        "-sn", "-dn"
    ])

    # --- FILTERS ---
    filters = []
    
    # RESOLUTION FIX: Only use scaling if the video is actually larger than 1080p.
    # This prevents the "3D Engine Bottleneck" on 1080p files.
    if w > 1920 or h > 1080:
        filters.append(f"scale_vaapi=w=1920:h=1080:format={hw_format}")
    elif use_hw_decode == False:
        # PADDING FIX: Non-standard resolutions (e.g. 1916x1036) crash Gen9.5 HW Encode (alignment issue).
        # We must pad to 1920x1080 in software before uploading to GPU.
        if w < 1920 or h < 1080:
             filters.append("pad=1920:1080:(ow-iw)/2:(oh-ih)/2")
        
        # If CPU decode, we MUST upload to GPU.
        filters.append(f"format={hw_format},hwupload=extra_hw_frames={extra_hw_frames}")
    
    # Denoise is currently 0, but the logic remains if you ever change it back.
    if DENOISE_LEVEL > 0:
        filters.append(f"denoise_vaapi=denoise={DENOISE_LEVEL}")

    # Only append -vf if we actually have filters. 
    # This enables the "Direct Path" (0% 3D Load) for 1080p content.
    if filters:
        cmd.extend(["-vf", ",".join(filters)])

    # --- ENCODER ---
    cmd.extend([
        "-c:v", "hevc_vaapi",
        "-vaapi_device", VAAPIDEVICE,
        "-profile:v", enc_profile,
        "-level:v", "5.1",
        "-global_quality", str(GLOBALQUALITYDEFAULT),
        "-b:v", "0", 
        
        # GOLDEN STANDARD SETTINGS (Gen9.5)
        "-bf", str(bf),                   # Native Limit for Hybrid Mode (Configurable)
        "-g", "240",
        "-rc_mode", "CQP",
        "-max_muxing_queue_size", "9999", # Prevents Muxer Overflow
        "-avoid_negative_ts", "make_zero" # Prevents End-of-Stream Crash
    ])

    # --- AUDIO ---
    audio_streams = get_audio_streams(movie_file)
    for i, stream in enumerate(audio_streams):
        idx = stream["index"]
        cmd.extend(["-map", f"0:{idx}"])
        cmd.extend([
            f"-c:a:{i}", "aac",
            f"-b:a:{i}", "256k" if stream["channels"] >= 6 else "192k",
            f"-ac:{i}", "2",
            f"-af:{i}", "aresample=ochl=stereo"
        ])
        if stream["lang"] != "und":
            cmd.extend([f"-metadata:s:a:{i}", f"language={stream['lang']}"])

    cmd.extend(["-y", str(output_file)])
    return (cmd, output_file)
