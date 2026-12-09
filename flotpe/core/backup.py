"""Safe timestamped backup helper — never overwrite game or save files without a backup."""

import datetime
import os
import shutil


def make_backup(path: str, backup_root: str | None = None) -> str | None:
    """Create a timestamped backup copy of `path` if it exists. Returns backup path or None."""
    if not path or not os.path.isfile(path):
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if backup_root:
        os.makedirs(backup_root, exist_ok=True)
        base = os.path.basename(path)
        dst = os.path.join(backup_root, f"{base}.bak-{stamp}")
    else:
        dst = f"{path}.bak-{stamp}"
    idx = 1
    cand = dst
    while os.path.exists(cand):
        cand = f"{dst}-{idx}"
        idx += 1
    shutil.copy2(path, cand)
    return cand
