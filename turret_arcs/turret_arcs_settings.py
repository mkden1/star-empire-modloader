"""turret_arcs_settings.py - what turret_arcs remembers: a colour for each turret (per ship) and whether the flight tooltip is on.

Kept in ``turret_arcs.json`` in the client's folder (``modloader.REPO_DIR``), written on a background thread so a save never
holds up the frame:

    {"colours": {"<ship type>": {"<mount number>": [r, g, b]}}, "flight_tooltip": true}

A mount with no entry uses the default palette, which gives each mount number its own hue. Colours are per ship type because
mount numbers mean different turrets on different hulls. A missing or broken file means the defaults; a bad entry is dropped.
"""

from __future__ import annotations

import json
import logging
import os
import threading

logger = logging.getLogger(__name__)

# One colour per mount number, far apart in hue; a mount keeps its colour while the fit changes.
MOUNT_COLOURS = ((95, 170, 255), (255, 170, 60), (100, 230, 180), (255, 100, 120), (190, 130, 255), (240, 220, 90),
                 (80, 220, 230), (255, 140, 200), (150, 230, 90), (255, 120, 60), (130, 160, 255), (210, 210, 210),
                 (90, 200, 140), (255, 190, 150), (170, 110, 255), (120, 230, 255))

# What the picker offers: the palette above, then a few plain ones.
PICKER_COLOURS = MOUNT_COLOURS + ((255, 255, 255), (150, 150, 150), (255, 70, 70), (230, 70, 220),
                                  (255, 255, 90), (170, 255, 70), (60, 210, 170), (255, 150, 90))

FILE_NAME = "turret_arcs.json"


def defaults() -> dict:
    return {"colours": {}, "flight_tooltip": True}


def _rgb(value) -> "tuple | None":
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    try:
        parts = tuple(int(part) for part in value)
    except (TypeError, ValueError):
        return None
    return parts if all(0 <= part <= 255 for part in parts) else None


def clean(raw) -> dict:
    """The settings in *raw* (what the file held), with anything unusable dropped and the rest filled in."""
    state = defaults()
    if not isinstance(raw, dict):
        return state
    if isinstance(raw.get("flight_tooltip"), bool):
        state["flight_tooltip"] = raw["flight_tooltip"]
    colours = raw.get("colours")
    if isinstance(colours, dict):
        for ship, mounts in colours.items():
            if not isinstance(ship, str) or not isinstance(mounts, dict):
                continue
            kept = {}
            for index, value in mounts.items():
                rgb = _rgb(value)
                if rgb is not None and str(index).lstrip("-").isdigit():
                    kept[str(int(index))] = list(rgb)
            if kept:
                state["colours"][ship] = kept
    return state


def colour_of(state: dict, ship_type, index: int) -> tuple:
    """The colour of a mount: the one set for it on this ship, else the palette's."""
    custom = (state.get("colours") or {}).get(str(ship_type or ""), {}).get(str(int(index)))
    rgb = _rgb(custom)
    return rgb if rgb is not None else MOUNT_COLOURS[int(index) % len(MOUNT_COLOURS)]


def with_colour(state: dict, ship_type, index: int, rgb) -> dict:
    """A copy of *state* with the mount's colour set (``None`` goes back to the palette's)."""
    out = clean(state)
    ship = str(ship_type or "")
    mounts = dict(out["colours"].get(ship, {}))
    if rgb is None:
        mounts.pop(str(int(index)), None)
    else:
        colour = _rgb(rgb)
        if colour is None:
            return out
        mounts[str(int(index))] = list(colour)
    if mounts:
        out["colours"][ship] = mounts
    else:
        out["colours"].pop(ship, None)
    return out


# ── the file ─────────────────────────────────────────────────────────────────

def _default_path() -> str:
    import modloader
    return os.path.join(str(modloader.REPO_DIR), FILE_NAME)


_path: "str | None" = None
settings: dict = defaults()
_write_lock = threading.Lock()
_synchronous = False                # tests write in place, so a test can read the file back


def path() -> str:
    global _path
    if _path is None:
        _path = _default_path()
    return _path


def load(file_path: "str | None" = None) -> dict:
    """(Re)read the file; a missing or broken one means the defaults. Call at start-up."""
    global _path, settings
    if file_path is not None:
        _path = file_path
    raw = None
    try:
        with open(path(), encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        logger.warning("turret_arcs: could not read %s; using the defaults", path())
    settings = clean(raw)
    return settings


def _write(target: str, state: dict) -> None:
    try:
        with _write_lock:
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            tmp = f"{target}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=2, sort_keys=True)
            os.replace(tmp, target)
    except Exception:
        logger.exception("turret_arcs: could not save %s", target)


def save(wait: bool = False) -> None:
    """Write the settings, on a background thread (the game's frame must never wait on a disk)."""
    snapshot = json.loads(json.dumps(settings))
    if _synchronous:
        _write(path(), snapshot)
        return
    worker = threading.Thread(target=_write, args=(path(), snapshot), name="turret_arcs_save", daemon=True)
    worker.start()
    if wait:
        worker.join()


def update(new_state: dict) -> None:
    """Make *new_state* the settings and save them."""
    global settings
    settings = clean(new_state)
    save()


def configure_for_tests(file_path: str) -> None:
    global _path, settings, _synchronous
    _path = file_path
    settings = defaults()
    _synchronous = True
