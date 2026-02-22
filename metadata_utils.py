#!/usr/bin/env python3
import logging
import urllib.request
import urllib.parse
import json
import re
from typing import Optional, Tuple
from config import TMDB_READ_ACCESS_TOKEN

logger = logging.getLogger(__name__)

def search_movie_tmdb(query: str, year: Optional[str] = None) -> Optional[Tuple[str, str]]:
    """
    Search for a movie on TMDB using the Read Access Token.
    
    Args:
        query (str): The search term (usually the sanitized filename).
        year (Optional[str]): The year to filter results, if known.
        
    Returns:
        Optional[Tuple[str, str]]: A tuple of (Title, Year) if found, else None.
    """
    if not TMDB_READ_ACCESS_TOKEN:
        logger.warning("TMDB_READ_ACCESS_TOKEN not set in config.")
        return None

    try:
        # --- Query Cleaning ---
        # Raw filenames often contain noise like [Group], (1080p), etc. that confuse the API.
        
        # 1. Remove content in brackets [] and ()
        clean_query = re.sub(r'\[.*?\]', '', query)
        clean_query = re.sub(r'\(.*?\)', '', clean_query)
        
        # 2. Replace separators with spaces
        clean_query = re.sub(r'[\._]', ' ', clean_query)
        
        # 3. Strip resolution and other common tags from the end
        clean_query = re.sub(r'(1080|720|2160)p?.*', '', clean_query, flags=re.IGNORECASE)
        
        clean_query = clean_query.strip()
        
        encoded_query = urllib.parse.quote(clean_query)
        url = f"https://api.themoviedb.org/3/search/movie?query={encoded_query}&include_adult=false&language=en-US&page=1"
        
        if year:
            url += f"&year={year}"
        
        headers = {
            "accept": "application/json",
            "Authorization": f"Bearer {TMDB_READ_ACCESS_TOKEN}"
        }

        # Execute Request
        req = urllib.request.Request(url, headers=headers)
        
        with urllib.request.urlopen(req) as response:
            if response.status != 200:
                logger.error(f"TMDB API returned status {response.status}")
                return None
            
            data = json.loads(response.read().decode('utf-8'))
            results = data.get('results', [])
            
            if not results:
                logger.info(f"No TMDB results found for: {clean_query}")
                return None
            
            # Take the first result (most relevant)
            movie = results[0]
            title = movie.get('title')
            release_date = movie.get('release_date', '') # Format: YYYY-MM-DD
            
            year_found = ""
            if release_date and len(release_date) >= 4:
                year_found = release_date[:4]
            
            if title:
                logger.info(f"TMDB Found: {title} ({year_found})")
                return title, year_found
            
            return None

    except Exception as e:
        logger.error(f"Error querying TMDB: {e}")
        return None
