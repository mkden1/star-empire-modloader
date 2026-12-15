"""turret_arcs_model.py - the geometry behind the Turret Layout's ARC RANGE view.

The game's Turret Layout draws every mount's firing arc as a small fan of one fixed size, so the angles show but not how far
each turret reaches. The server sends each mount's real reach (``effective_range``, in world units, controllers and plugins
already in it), its facing and its arc (``effective_min_angle`` / ``effective_max_angle``, relative to the facing), and the
mount's place on the hull (``x`` forward, ``y`` to the right, in the same world units). This module turns those into mounts
that can be drawn to scale, and answers "which turrets reach this point?".

Pure: no pygame, no window, no disk. Angles are the game's: 0 is straight ahead, increasing clockwise. A point is
``(forward, right)`` in world units from the ship's centre; a screen point is ``(x, y)`` pixels with the ship's nose up.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

FULL_CIRCLE_SPAN = 359.5            # the game's own limit: an arc this wide is drawn (and works) as a full circle


@dataclass(frozen=True)
class Mount:
    """One loaded turret mount, ready to draw."""
    index: int
    name: str
    point_defense: bool
    x: float                         # forward of the ship's centre, world units
    y: float                         # right of the ship's centre, world units
    facing: float                    # degrees
    lo: float                        # arc start, degrees from the facing
    hi: float                        # arc end, degrees from the facing
    reach: float                     # world units
    dps: float

    @property
    def span(self) -> float:
        return min(360.0, max(0.0, self.hi - self.lo))

    @property
    def full_circle(self) -> bool:
        return self.span >= FULL_CIRCLE_SPAN


def _number(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def mounts_from(hardpoints) -> "tuple[list[Mount], int]":
    """``(loaded mounts with a reach, how many mounts hold no weapon)`` from the server's ``hardpoints`` list.

    The mounts keep the server's order. A mount whose range is not known (an older server) is left out and counted with the
    empty ones, since there is nothing to draw to scale."""
    mounts: list = []
    skipped = 0
    for fallback_index, hardpoint in enumerate(hardpoints or ()):
        if not isinstance(hardpoint, dict):
            continue
        reach = _number(hardpoint.get("effective_range"))
        if not hardpoint.get("weapon_type") or reach <= 0.0:
            skipped += 1
            continue
        lo = _number(hardpoint.get("effective_min_angle", hardpoint.get("min_angle")), -90.0)
        hi = _number(hardpoint.get("effective_max_angle", hardpoint.get("max_angle")), 90.0)
        if hi < lo:
            lo, hi = hi, lo
        definition = hardpoint.get("weapon_def") if isinstance(hardpoint.get("weapon_def"), dict) else {}
        mounts.append(Mount(
            index=int(_number(hardpoint.get("index"), fallback_index)),
            name=str(definition.get("display_name") or hardpoint.get("weapon_type")).replace("_", " "),
            point_defense=hardpoint.get("kind") == "point_defense",
            x=_number(hardpoint.get("x")), y=_number(hardpoint.get("y")),
            facing=_number(hardpoint.get("facing")), lo=lo, hi=hi, reach=reach,
            dps=max(0.0, _number(hardpoint.get("effective_dps")))))
    return mounts, skipped


# ── screen geometry ──────────────────────────────────────────────────────────

def heading(angle_degrees: float) -> "tuple[float, float]":
    """Screen unit vector for an angle (0 up, clockwise)."""
    radians = math.radians(angle_degrees)
    return math.sin(radians), -math.cos(radians)


def to_screen(forward: float, right: float, centre, scale: float) -> "tuple[float, float]":
    """A world point (forward, right) on the screen, the ship's centre at *centre*, nose up."""
    return centre[0] + right * scale, centre[1] - forward * scale


def to_world(px: float, py: float, centre, scale: float) -> "tuple[float, float]":
    """The world point (forward, right) under a screen point."""
    return (centre[1] - py) / scale, (px - centre[0]) / scale


def wedge_points(mount: Mount, centre, scale: float, *, max_step: float = 6.0) -> list:
    """The outline of the mount's arc at its real reach: the mount first, then points along the far edge. A full circle
    has no mount point (it is a ring around the mount, ``circle_of``)."""
    origin = to_screen(mount.x, mount.y, centre, scale)
    radius = mount.reach * scale
    span = mount.span
    steps = max(2, int(math.ceil(span / max(1.0, max_step))))
    points = [] if mount.full_circle else [origin]
    for step in range(steps + 1):
        dx, dy = heading(mount.facing + mount.lo + span * step / steps)
        points.append((origin[0] + dx * radius, origin[1] + dy * radius))
    return points


def circle_of(mount: Mount, centre, scale: float) -> "tuple[tuple[float, float], float]":
    """``(centre, radius)`` in pixels of a full-circle mount's reach."""
    return to_screen(mount.x, mount.y, centre, scale), mount.reach * scale


def label_point(mount: Mount, centre, scale: float, inset: float = 0.0) -> "tuple[float, float]":
    """Where to write the mount's number: on its far edge, in the middle of the arc (straight ahead of a full circle's
    facing), pulled in by *inset* pixels."""
    origin = to_screen(mount.x, mount.y, centre, scale)
    middle = mount.facing + (mount.lo + mount.hi) / 2.0 if not mount.full_circle else mount.facing
    dx, dy = heading(middle)
    radius = max(0.0, mount.reach * scale - inset)
    return origin[0] + dx * radius, origin[1] + dy * radius


# ── the arcs in the flight view ──────────────────────────────────────────────

def hardpoint_world(ship_x: float, ship_y: float, ship_angle: float, forward: float, right: float) -> "tuple[float, float]":
    """A mount's place in the world, given the ship's place and heading (degrees): the game's own formula for its aim overlay
    (the hull offset turned with the ship; the world's y grows downward on screen)."""
    radians = math.radians(ship_angle)
    sine, cosine = math.sin(radians), math.cos(radians)
    return ship_x + forward * sine + right * cosine, ship_y - forward * cosine + right * sine


def ship_frame(ship_angle: float, dx: float, dy: float) -> "tuple[float, float]":
    """``(forward, right)`` of a world offset (dx, dy) from the ship: ``hardpoint_world``'s turn undone, so a point under the
    cursor in the flight view can be asked which mounts reach it."""
    radians = math.radians(ship_angle)
    sine, cosine = math.sin(radians), math.cos(radians)
    return dx * sine - dy * cosine, dx * cosine + dy * sine


def tip_rows(hits, limit: int = 6) -> "tuple[list, int]":
    """The turrets a tooltip lists, biggest damage first (ties by mount number): ``([(index, name, dps)], how many were left out)``."""
    ordered = sorted(hits, key=lambda mount: (-mount.dps, mount.index))
    return [(mount.index, mount.name, mount.dps) for mount in ordered[:limit]], max(0, len(ordered) - limit)


def arc_step_degrees(radius_px: float, tolerance_px: float = 0.5) -> float:
    """How many degrees one segment of an arc of *radius_px* may cover and still stay within *tolerance_px* of the true curve
    (6 degrees at most, half a degree at least, so a huge arc costs a bounded number of points)."""
    if radius_px <= 0.0:
        return 6.0
    return max(0.5, min(6.0, math.degrees(math.sqrt(8.0 * tolerance_px / radius_px))))


def sweep_points(origin, radius_px: float, start_degrees: float, end_degrees: float) -> list:
    """Screen points along the arc of *radius_px* around *origin* from one heading to the other (0 up, clockwise)."""
    span = end_degrees - start_degrees
    steps = max(2, int(math.ceil(abs(span) / arc_step_degrees(radius_px))))
    out = []
    for step in range(steps + 1):
        dx, dy = heading(start_degrees + span * step / steps)
        out.append((origin[0] + dx * radius_px, origin[1] + dy * radius_px))
    return out


def circle_on_screen(centre, radius: float, width: float, height: float) -> bool:
    """Does a circle of *radius* around *centre* cross a *width* x *height* screen? (One that never reaches it, or is bigger
    than the screen on every side, has nothing to draw.)"""
    cx, cy = centre
    near = math.hypot(cx - min(max(cx, 0.0), width), cy - min(max(cy, 0.0), height))
    far = max(math.hypot(cx - px, cy - py) for px in (0.0, width) for py in (0.0, height))
    return near <= radius <= far


# ── scale and rings ──────────────────────────────────────────────────────────

def reach_of(mounts) -> float:
    """The farthest any mount's far edge is from the ship's centre (its reach plus how far out the mount sits)."""
    return max((mount.reach + math.hypot(mount.x, mount.y) for mount in mounts), default=0.0)


def fit_scale(mounts, width: float, height: float, margin: float = 0.92) -> float:
    """Pixels per world unit at which the farthest edge just fits the smaller half of a *width* x *height* canvas."""
    far = reach_of(mounts)
    if far <= 0.0:
        return 1.0
    return max(1e-6, min(width, height) / 2.0 * margin / far)


def ring_step(scale: float, min_pixels: float = 64.0) -> float:
    """A round ring spacing (1, 2 or 5 times a power of ten, in world units) at least *min_pixels* apart on screen."""
    if scale <= 0.0:
        return 1000.0
    wanted = min_pixels / scale
    magnitude = 10.0 ** math.floor(math.log10(wanted))
    for factor in (1.0, 2.0, 5.0, 10.0):
        if magnitude * factor >= wanted:
            return magnitude * factor
    return magnitude * 10.0


def units(value: float) -> str:
    """A distance as the HUD writes it: 9,572 and 12.5k."""
    value = float(value)
    if abs(value) >= 100_000:
        return f"{value / 1000:,.0f}k"
    if abs(value) >= 10_000 and abs(value) % 1000 == 0:
        return f"{value / 1000:,.0f}k"
    return f"{value:,.0f}"


def short_units(value: float) -> str:
    """A ring's distance: 500, 2k, 2.5k."""
    value = float(value)
    return f"{value / 1000:g}k" if abs(value) >= 1000 else f"{value:g}"


def dps_text(value: float) -> str:
    """Damage per second as the game shows it: 55k, 1.2M."""
    value = float(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1000:
        return f"{value / 1000:,.0f}k"
    return f"{value:,.0f}"


# ── what reaches a point ─────────────────────────────────────────────────────

def _angle_in_arc(bearing: float, mount: Mount) -> bool:
    """Is *bearing* (degrees, any range) inside the mount's arc? The arc's ends may reach past +-180."""
    if mount.full_circle:
        return True
    offset = (bearing - mount.facing + 180.0) % 360.0 - 180.0
    return any(mount.lo - 1e-9 <= offset + turn <= mount.hi + 1e-9 for turn in (-360.0, 0.0, 360.0))


def reaches(mount: Mount, forward: float, right: float) -> bool:
    """Can this mount hit the world point (forward, right)?"""
    dx, dy = forward - mount.x, right - mount.y
    if math.hypot(dx, dy) > mount.reach:
        return False
    if dx == 0.0 and dy == 0.0:
        return True
    return _angle_in_arc(math.degrees(math.atan2(dy, dx)), mount)


def covering(mounts, forward: float, right: float) -> list:
    """The mounts that can hit the world point, in the order given."""
    return [mount for mount in mounts if reaches(mount, forward, right)]


def bearing_and_distance(forward: float, right: float) -> "tuple[float, float]":
    """``(bearing in 0-360 degrees, distance)`` of a world point from the ship's centre."""
    return math.degrees(math.atan2(right, forward)) % 360.0, math.hypot(forward, right)
