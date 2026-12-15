"""support_target_model.py - the choices behind the heal target, pure (no pygame, nothing of the game's):

  * who counts as an ally (squad mates and coalition members, never yourself, never a docked or unseen ship),
  * the order the cycle key walks them in (nearest first, then "no heal target" before it starts over),
  * which ally is the most hurt (lowest shields, nearest on a tie),
  * which weapon is the support beam (a transference weapon: the server's weapon definitions flag it).
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Ally:
    pid: object
    name: str
    distance: float
    fraction: float          # shields now / shields at most; 1.0 when the ship does not say


def names_of(values) -> "frozenset[str]":
    """Player names in *values* (a list from the squad or coalition state), compared without case."""
    out = set()
    for value in values or ():
        text = str(value or "").strip().casefold()
        if text:
            out.add(text)
    return frozenset(out)


def display_name(entity: dict) -> str:
    return str(entity.get("display_name") or entity.get("username") or "?")


def shield_fraction(entity: dict) -> float:
    """How full the ship's shields are, 0-1 (1.0 when the ship does not report them: unknown reads as healthy)."""
    try:
        top = float(entity.get("max_shields") or 0.0)
        if top <= 0.0:
            return 1.0
        return max(0.0, min(1.0, float(entity.get("shields", top)) / top))
    except (TypeError, ValueError):
        return 1.0


def allies(entities, me_name: str, squad, coalition, origin, visible=None) -> "list[Ally]":
    """The allies among *entities* (``(pid, entity)`` pairs), nearest first. An ally is a squad mate or a coalition member
    (``squad`` and ``coalition`` from ``names_of``); not you, not docked, and passing ``visible(entity)`` when one is given
    (a cloaked coalition member you cannot see is not offered)."""
    me = str(me_name or "").strip().casefold()
    wanted = set(squad) | set(coalition)
    rows = []
    for pid, entity in entities:
        username = str(entity.get("username") or "").strip().casefold()
        if not username or username == me or username not in wanted or entity.get("docked"):
            continue
        try:
            dx, dy = float(entity["x"]) - float(origin[0]), float(entity["y"]) - float(origin[1])
        except (KeyError, TypeError, ValueError):
            continue
        if visible is not None and not visible(entity):
            continue
        rows.append(Ally(pid, display_name(entity), math.hypot(dx, dy), shield_fraction(entity)))
    rows.sort(key=lambda ally: (ally.distance, ally.name.casefold(), str(ally.pid)))
    return rows


def cycle(rows, current, step: int = 1):
    """The ally after *current* in *rows* (nearest first); past the last one there is none (the heal target is cleared), and the
    press after that starts again at the nearest. With nothing set, or a *current* that is not in *rows* any more, a forward
    step lands on the nearest and a backward one on the farthest. ``None`` means "no heal target"."""
    if not rows:
        return None
    pids = [ally.pid for ally in rows]
    if current not in pids:
        return pids[0] if step >= 0 else pids[-1]
    index = pids.index(current) + (1 if step >= 0 else -1)
    return pids[index] if 0 <= index < len(pids) else None


def most_hurt(rows):
    """The ally with the lowest shields, the nearer one on a tie; with everyone full, the nearest. ``None`` with no allies."""
    if not rows:
        return None
    return min(rows, key=lambda ally: (ally.fraction, ally.distance)).pid


def weapon_kind(inventory, slot) -> "str | None":
    """The ``Kind`` line ("Transference Beam", ...) of the item in the active weapon slot, from the ship's inventory rows: the
    game numbers the weapons by their place in the rows sorted by slot name (its own ``wpn_N`` rows and the active-slot marker).
    None while the inventory has no such row or the row has no Kind."""
    try:
        wanted = int(slot)
    except (TypeError, ValueError):
        return None
    weapons = sorted((row for row in inventory or () if isinstance(row, dict) and str(row.get("slot") or "").startswith("weapon_")),
                     key=lambda row: str(row.get("slot")))
    if not 0 <= wanted < len(weapons):
        return None
    stats = weapons[wanted].get("stats")
    for key, value in (stats.items() if isinstance(stats, dict) else ()):
        if str(key).strip().casefold() == "kind" and value:
            return str(value)
    return None


def is_support_kind(kind) -> bool:
    """Is a weapon's Kind a transference (heal) beam?"""
    return "transference" in str(kind or "").casefold()


HEAL_WORDS = ("transference", "transfer", "heal", "mend", "repair", "restor")


def _heals(definition) -> bool:
    """A weapon row that heals: the game itself calls a weapon healing when the server sent it a numeric ``hps`` (its Specs
    page reads HPS and HPH for it); the other markers are kept for a definition list that names it differently."""
    hps = definition.get("hps")
    if isinstance(hps, (int, float)) and not isinstance(hps, bool):
        return True
    if definition.get("is_transference"):
        return True
    try:
        return float(definition.get("transference_healing") or 0.0) > 0.0
    except (TypeError, ValueError):
        return False


def support_weapon_names(weapon_defs) -> "frozenset[str]":
    """The display names of the heal (transference) weapons among weapon rows (the server's weapon definitions, or the weapons of
    its ship specs): a numeric ``hps``, ``is_transference``, or a transference healing value."""
    return frozenset(str(wd.get("display_name")) for wd in weapon_defs or ()
                     if isinstance(wd, dict) and wd.get("display_name") and _heals(wd))


def known_weapon_names(weapon_defs) -> "frozenset[str]":
    """Every weapon the rows name."""
    return frozenset(str(wd.get("display_name")) for wd in weapon_defs or ()
                     if isinstance(wd, dict) and wd.get("display_name"))


def is_support_weapon(active_name, names, known=frozenset()) -> bool:
    """Is the active weapon a heal beam? ``names`` are the weapons known to heal and ``known`` every weapon the ship's specs list
    (the authority: a listed weapon with no ``hps`` is a damage weapon whatever it is called). A weapon the specs do not list
    (yet) counts by words in its name."""
    text = str(active_name or "")
    if not text:
        return False
    if text in names:
        return True
    if text in known:
        return False
    return any(word in text.casefold() for word in HEAL_WORDS)
