"""Storage and cache management for downloaded ZIPs and generated outputs."""

import shutil
import time
from pathlib import Path
from typing import Any, Dict, List

from .config import OUTPUT_DIR, WORK_DIR


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def _list_folder_entries(root: Path, kind: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    if not root.is_dir():
        return entries

    now = time.time()
    for child in root.iterdir():
        if child.name.startswith("."):
            continue
        try:
            stat = child.stat()
            size = _dir_size(child)
            file_count = sum(1 for f in child.rglob("*") if f.is_file()) if child.is_dir() else 1

            # Collect downloadable output files for outputs list
            files_preview: List[Dict[str, Any]] = []
            if kind == "output" and child.is_dir():
                for f in sorted(child.rglob("*")):
                    if f.is_file() and not f.name.startswith("."):
                        files_preview.append({
                            "name": f.name,
                            "path": str(f),
                            "size": f.stat().st_size,
                            "ext": f.suffix.lower().lstrip("."),
                        })

            entries.append({
                "id": child.name,
                "name": child.name,
                "kind": kind,
                "path": str(child),
                "size": size,
                "file_count": file_count,
                "mtime": stat.st_mtime,
                "age_seconds": max(0, int(now - stat.st_mtime)),
                "files": files_preview,
            })
        except OSError:
            continue

    entries.sort(key=lambda e: float(e["mtime"]), reverse=True)
    return entries


def get_storage_summary() -> Dict[str, Any]:
    """Return full disk usage breakdown for cache and outputs."""
    cache_items = _list_folder_entries(WORK_DIR, "cache")
    output_items = _list_folder_entries(OUTPUT_DIR, "output")

    cache_bytes = sum(int(i["size"]) for i in cache_items)
    output_bytes = sum(int(i["size"]) for i in output_items)

    return {
        "cache_dir": str(WORK_DIR),
        "output_dir": str(OUTPUT_DIR),
        "cache_bytes": cache_bytes,
        "output_bytes": output_bytes,
        "total_bytes": cache_bytes + output_bytes,
        "cache_count": len(cache_items),
        "output_count": len(output_items),
        "cache_items": cache_items,
        "output_items": output_items,
    }


def delete_storage_item(kind: str, item_id: str) -> bool:
    """Safely delete a single cache or output entry by folder name."""
    if not item_id or "/" in item_id or "\\" in item_id or item_id in (".", ".."):
        raise ValueError("شناسه فایل معتبر نیست.")

    base = WORK_DIR if kind == "cache" else OUTPUT_DIR if kind == "output" else None
    if base is None:
        raise ValueError("نوع حافظه معتبر نیست.")

    target = (base / item_id).resolve()
    if not str(target).startswith(str(base.resolve())) or target == base.resolve():
        raise ValueError("مسیر غیرمجاز است.")

    if not target.exists():
        return False

    if target.is_dir():
        shutil.rmtree(target, ignore_errors=False)
    else:
        target.unlink()
    return True


def clear_storage_bucket(kind: str) -> int:
    """Delete all items inside cache or outputs. Returns number of deleted entries."""
    base = WORK_DIR if kind == "cache" else OUTPUT_DIR if kind == "output" else None
    if base is None:
        raise ValueError("نوع حافظه معتبر نیست.")

    deleted = 0
    if not base.is_dir():
        return 0

    for child in list(base.iterdir()):
        if child.name.startswith("."):
            continue
        try:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
            deleted += 1
        except OSError:
            continue
    return deleted


def cleanup_session_cache(session_key: str) -> None:
    """Remove a specific session's temporary cache directory."""
    if not session_key or "/" in session_key or "\\" in session_key:
        return
    target = (WORK_DIR / session_key).resolve()
    if str(target).startswith(str(WORK_DIR.resolve())) and target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
