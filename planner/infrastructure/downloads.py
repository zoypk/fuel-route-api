from pathlib import Path
import os
import tempfile
import httpx
from planner.domain.errors import PlanningError


def download_cached(url: str, destination: Path, user_agent: str, *, max_bytes=100_000_000, refresh=False):
    """One bounded, cached operator-triggered download. No retry storm or ZIP extraction."""
    if destination.exists() and not refresh:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent, suffix=".download")
    try:
        with os.fdopen(fd, "wb") as output:
            with httpx.stream("GET", url, headers={"User-Agent": user_agent}, timeout=180, follow_redirects=True) as response:
                response.raise_for_status()
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise PlanningError("download_too_large", "The geography download exceeded its size limit.", 503)
                    output.write(chunk)
        os.replace(temporary, destination)
    except httpx.HTTPError as exc:
        raise PlanningError("download_failed", "The geography download failed. Retry the command or provide a local file.", 503) from exc
    finally:
        Path(temporary).unlink(missing_ok=True)
    return destination
