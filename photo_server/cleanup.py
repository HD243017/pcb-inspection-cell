"""Preview by default. Only known inspection images in past date folders."""
import argparse
from datetime import date, datetime
from photo_server import ROOT, CONFIG, NAME, day_folder, free_gb, safe_child


def clean(root, apply=False, today=None):
    today = today or date.today()
    if root.resolve() != root.absolute() or root.is_symlink():
        raise ValueError("linked root")
    if any(type(v) is not int or v <= 0 for v in CONFIG.values()):
        raise ValueError("Expected positive integer settings")
    low = free_gb(root) < CONFIG["min_free_gb"]
    for folder in sorted(root.iterdir()):
        try:
            day_folder(root, folder.name)
        except (ValueError, RuntimeError, OSError):
            continue
        age = (today - datetime.strptime(folder.name, "%Y%m%d").date()).days
        if age <= 0 or not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            if not NAME.fullmatch(p.name) or p.is_symlink() or not p.is_file():
                continue
            raw = p.name.endswith("_raw.png")
            if age >= CONFIG["raw_days" if raw else "view_days"] or (raw and low):
                safe_child(folder, p.name)
                print("delete" if apply else "preview", p)
                if apply:
                    p.unlink()
                    if low:
                        low = free_gb(root) < CONFIG["min_free_gb"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    clean(ROOT, parser.parse_args().apply)
