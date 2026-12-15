"""support_target.py - a separate heal target for the transference (shield) beam.

A Guardian fires missiles at whatever is targeted, and has to target a friendly ship to heal it with the transference beam, so
healing someone means giving up the enemy and picking the enemy again afterwards. This mod keeps a SECOND target, the heal
target, next to the game's one:

  * H cycles it through your squad mates and coalition members in sight, nearest first (past the last one it is cleared, the
    next press starts again); Shift+H picks the most hurt one; Ctrl+H clears it; Shift+click on a ship sets it (Shift+click on
    the heal target clears it);
  * while the active weapon is a transference beam, firing uses the heal target instead of the game's target. Every other
    weapon, the turrets and everything else keep using the game's target, which is never touched. Switch weapons with E and the
    target follows: missiles go to the enemy, the beam goes to the ally;
  * Ctrl+Space (the game's timed autofire) with a heal target set and the beam active holds the beam on the heal target: it needs
    no target of the game's and keeps going when that changes, so the quick-bar missiles can follow the enemy meanwhile;
  * the heal target is marked in the world with a ring, its name and a shield bar, and a dotted line from your ship while the
    beam is the active weapon.

Firing stays the player's: Space, or the game's own Ctrl+Space hold, which follows the heal target while the beam is active.
Off with STAR_EMPIRE_NO_SUPPORT_TARGET=1.

How it hooks in: Client.py calls ``fire_target`` right after it has chosen the fire target, ``on_key`` from one added H branch
next to Q's, ``filter_events`` on the frame's events (the Shift+click), and a function runs after the game's
``_draw_turret_aim_overlay`` (drawn every frame in flight) for the marker. The hooks are total: an error switches the mod off for
the session and the game carries on as if it were not there.
"""

from __future__ import annotations

import logging
import math
import os
import time

import pygame

import support_target_model as model

logger = logging.getLogger(__name__)

ENV_OFF = "STAR_EMPIRE_NO_SUPPORT_TARGET"
RING, RING_ACTIVE = (40, 170, 150), (70, 240, 210)
PLATE, WARN, INFO = (8, 12, 18), (255, 180, 60), (110, 225, 205)

_failed = False


def _switch_off(where: str) -> None:
    global _failed
    if not _failed:
        _failed = True
        logger.exception("support_target: switched off for this session (%s)", where)


def enabled() -> bool:
    return not _failed and not os.environ.get(ENV_OFF)


def reset_for_tests() -> None:
    global _failed
    _failed = False


def _state(win) -> dict:
    state = win.__dict__.get("_support_target")
    if state is None:
        state = {"pid": None, "name": "", "armed": False, "names": (None, frozenset(), frozenset()), "labels": {},
                 "told": None, "swapped": None, "kind": (None, None)}
        win.__dict__["_support_target"] = state
    return state


def _say(win, text: str, colour=INFO) -> None:
    try:
        win.chat_log(text, colour)
    except Exception:
        logger.debug("support_target: no chat line for %r", text)


# ── the heal target ──────────────────────────────────────────────────────────

def current(win) -> "tuple | None":
    """``(pid, entity)`` of the heal target if it is still in the system and undocked, else None (and it is cleared)."""
    state = _state(win)
    pid = state["pid"]
    if pid is None:
        return None
    with win._lock:
        entity = win._remote_entities.get(pid)
        entity = dict(entity) if entity else None
    if entity is None or entity.get("docked"):
        name = state["name"]
        state["pid"], state["name"] = None, ""
        _say(win, f"Heal target lost: {name}", WARN)
        return None
    return pid, entity


def _set(win, pid, name: str = "", fraction: "float | None" = None) -> None:
    state = _state(win)
    state["pid"], state["name"] = pid, name if pid is not None else ""
    if pid is None:
        _say(win, "Heal target cleared.")
    else:
        shields = "" if fraction is None else f"  (shields {fraction * 100:.0f}%)"
        _say(win, f"Heal target: {name}{shields}")


def ally_rows(win) -> list:
    """Squad mates and coalition members in sight, nearest first."""
    with win._lock:
        entities = list(win._remote_entities.items())
    detection = float((win._find_my_entity() or {}).get("effective_detection", 1.0))
    return model.allies(entities, getattr(win, "_username", ""),
                        model.names_of((getattr(win, "_squad_state", None) or {}).get("members")),
                        model.names_of((getattr(win, "_coalition_state", None) or {}).get("members")),
                        (win._local_x, win._local_y), lambda entity: win._visible_to_local(entity, detection))


def beam_active(win, me=None) -> bool:
    """Is the weapon in the active slot a transference beam?"""
    state = _state(win)
    me = me if me is not None else win._find_my_entity()
    weapon = str((me or {}).get("active_weapon_name") or "")
    inventory, slot = getattr(win, "_inventory", None), (me or {}).get("active_weapon_slot", 0)
    cache_key = (id(inventory), len(inventory or ()), slot, weapon)     # the name is in it: a swapped weapon is a new key
    if state["kind"][0] != cache_key:
        state["kind"] = (cache_key, model.weapon_kind(inventory, slot))
    kind = state["kind"][1]
    if kind is not None:                                   # the fitted item's own "Kind: Transference Beam" line decides
        return model.is_support_kind(kind)
    defs = getattr(win, "_weapon_defs", None) or []        # no such line yet (inventory not loaded): what else says it heals
    specs = getattr(win, "_ship_specs_data", None)
    rows = specs.get("weapons") if isinstance(specs, dict) else None
    rows = rows if isinstance(rows, list) else []
    key = (id(defs), len(defs), id(rows), len(rows))
    if state["names"][0] != key:
        state["names"] = (key, model.support_weapon_names(defs) | model.support_weapon_names(rows),
                          model.known_weapon_names(rows))
    return model.is_support_weapon(weapon, state["names"][1], state["names"][2])


def _announce(win, state: dict, active: bool, weapon: str, name: str) -> None:
    """Say in the chat what the active weapon will do, whenever the weapon, the beam test or the heal target changes: so a weapon
    this mod does not recognise as a heal beam shows itself at once instead of silently firing at the game's target."""
    key = (weapon, active, state["pid"])
    if state["told"] == key:
        return
    state["told"] = key
    if active:
        _say(win, f"Heal beam ({weapon}) fires at {name}; your other weapons fire at your normal target.")
    else:
        _say(win, f"Active weapon '{weapon}' is not known as a heal beam: it fires at your normal target.", WARN)


def descriptor(win, pid) -> "dict | None":
    """The game's own target descriptor for the ship *pid* (position, lead, relation, the ids a fire message carries), got by
    letting the game resolve a target slate that holds only that ship, then putting the real targets back at once. Every
    ``_targeted_*`` field is saved and restored, so a slot a game update adds is covered too."""
    slots = {name: value for name, value in vars(win).items() if name.startswith("_targeted_")}
    try:
        for name, value in slots.items():
            setattr(win, name, False if isinstance(value, bool) else None)
        win._targeted_pid = pid
        return win._resolve_target()
    finally:
        for name, value in slots.items():
            setattr(win, name, value)


def fire_target(win, target, me_ent):
    """What Client.py calls once it has chosen the fire target: with a heal target set and a transference beam active, the heal
    target's descriptor; otherwise *target* itself, untouched."""
    if not enabled():
        return target
    try:
        if _state(win)["pid"] is None or not beam_active(win, me_ent):
            return target
        held = current(win)
        if held is None:
            return target
        found = descriptor(win, held[0])
        if found is not None:
            sent = (str((me_ent or {}).get("active_weapon_name")), held[0])
            if _state(win)["swapped"] != sent:                     # once per weapon and heal target, for the client log
                _state(win)["swapped"] = sent
                logger.info("support_target: firing '%s' at heal target %s (kind %s, target_id %s, npc_target_id %s)", sent[0],
                            held[0], found.get("kind"), found.get("target_id"), found.get("npc_target_id"))
            return found
        return target
    except Exception:
        _switch_off("fire_target()")
        return target


# ── the game's autofire, on the heal target ──────────────────────────────────

AUTOFIRE_KEY = ("support_target", "heal")


def start_autofire(win) -> bool:
    """Ctrl+Space (from the game's key chain) with a heal target set and a transference beam active: hold the trigger on the heal
    target with the game's own timed autofire, whatever the game's target is and however it changes (the quick-bar missiles
    follow that one). True when it engaged, and the game's own start is then skipped; False hands Ctrl+Space back to the game."""
    if not enabled():
        return False
    try:
        held = current(win)
        if held is None or not beam_active(win):
            return False
        win._autofire.start(time.monotonic(), AUTOFIRE_KEY)
        _say(win, f"Autofire engaged on heal target {model.display_name(held[1])} for up to {win._autofire.duration_s:g} seconds.",
             (100, 220, 140))
        return True
    except Exception:
        _switch_off("start_autofire()")
        return False


def autofire_inputs(win, key, target):
    """The two things the game checks about its autofire every frame, its selection key and the live target: while the hold is
    the heal target's they are the heal target's, so it needs no selection of the game's and does not end when that changes. It
    ends, with the game's own "target lost" line, when the heal target is gone or the weapon is no longer the beam; plain Space
    and the time limit end it as they do any autofire. Any other hold gets *key* and *target* back untouched."""
    if not enabled():
        return key, target
    try:
        if win._autofire.target_key != AUTOFIRE_KEY:
            return key, target
        held = current(win)
        found = descriptor(win, held[0]) if held is not None and beam_active(win) else None
        return (AUTOFIRE_KEY if found is not None else key), found
    except Exception:
        _switch_off("autofire_inputs()")
        return key, target


# ── the keys ─────────────────────────────────────────────────────────────────

def on_key(win, event) -> None:
    """The H key (from the game's key chain, next to Q): cycle, Shift = the most hurt, Ctrl = clear."""
    if not enabled():
        return
    try:
        state = _state(win)
        mods = int(getattr(event, "mod", 0) or 0)
        if mods & pygame.KMOD_CTRL:
            if state["pid"] is not None:
                _set(win, None)
            return
        rows = ally_rows(win)
        if not rows:
            _say(win, "No squad or coalition ship in sight to heal.", WARN)
            return
        pid = model.most_hurt(rows) if mods & pygame.KMOD_SHIFT else model.cycle(rows, state["pid"], 1)
        chosen = next((ally for ally in rows if ally.pid == pid), None)
        _set(win, pid, chosen.name if chosen else "", chosen.fraction if chosen else None)
    except Exception:
        _switch_off("on_key()")


def _blocked(win, pos) -> bool:
    """Is the point over something of the game's other than the world (a panel, a window, the map, a station screen)?"""
    try:
        if getattr(win, "_galaxy_map_open", False) or getattr(win, "_station_overlay", None) is not None:
            return True
        manager = getattr(win, "_gui_windows", None)
        return bool(manager is not None and manager.route_pointer(pos).blocked)
    except Exception:
        return False


def _ship_under(win, pos):
    """The player ship under *pos* the way a plain click would pick it (the same hit test and near-miss bubble), or None."""
    surface = pygame.display.get_surface()
    if surface is None or win._find_my_entity() is None:
        return None
    width, height = surface.get_size()

    def to_screen(wx, wy):
        return ((wx - win._cam_x) * win._zoom + width * 0.5, (wy - win._cam_y) * win._zoom + height * 0.5)

    pid, _npc, assisted = win._pick_ship_click(pos, win._get_interpolated_entities(), to_screen)
    if pid is None and assisted and assisted[0] == "_targeted_pid":
        pid = assisted[1]
    return pid


def filter_events(win, events):
    """The frame's events, minus a Shift+left press on a ship (it sets or clears the heal target; the game never sees it, nor the
    release that follows). Everything else passes untouched. Total."""
    if not enabled():
        return events
    try:
        state = _state(win)
        kept = []
        for event in events:
            kind = event.type
            if (kind == pygame.MOUSEBUTTONDOWN and getattr(event, "button", 0) == 1
                    and pygame.key.get_mods() & pygame.KMOD_SHIFT and not _blocked(win, event.pos)):
                pid = _ship_under(win, event.pos)
                if pid is not None:
                    if pid == state["pid"]:
                        _set(win, None)
                    else:
                        with win._lock:
                            entity = dict(win._remote_entities.get(pid) or {})
                        _set(win, pid, model.display_name(entity), model.shield_fraction(entity))
                    state["armed"] = True
                    continue
            elif kind == pygame.MOUSEBUTTONUP and getattr(event, "button", 0) == 1 and state["armed"]:
                state["armed"] = False
                continue
            kept.append(event)
        return kept
    except Exception:
        _switch_off("filter_events()")
        return events


# ── the marker ───────────────────────────────────────────────────────────────

def _label(win, text: str, colour: tuple):
    cache = _state(win)["labels"]
    key = (text, colour)
    surface = cache.get(key)
    if surface is None:
        surface = win._F(11, True).render(text, True, colour)
        try:
            from gl_ui_renderer import mark_static_surface
            mark_static_surface(surface)
        except Exception:
            pass
        if len(cache) >= 48:
            cache.clear()
        cache[key] = surface
    return surface


def _dotted(screen, colour, start, end, dash: float = 7.0, gap: float = 9.0) -> None:
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    if length < 1.0:
        return
    ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    step = dash + gap
    for index in range(min(int(length // step) + 1, 160)):
        near, far = index * step, min(index * step + dash, length)
        pygame.draw.line(screen, colour, (start[0] + ux * near, start[1] + uy * near),
                         (start[0] + ux * far, start[1] + uy * far), 1)


def after_draw(self, *args, **kwargs) -> None:
    """Runs after the game's ``_draw_turret_aim_overlay`` (every frame in flight): the heal target's marker."""
    if not enabled():
        return
    try:
        draw_marker(self, args[0] if args else None)
    except Exception:
        _switch_off("after_draw()")


def draw_marker(win, ctx) -> "pygame.Rect | None":
    """A ring, the name and a shield bar on the heal target, and a dotted line from the ship while the beam is the active
    weapon. Returns the marker's label rectangle (None when nothing was drawn)."""
    if ctx is None or _state(win)["pid"] is None:
        return None
    held = current(win)
    if held is None:
        return None
    pid, entity = held
    _announce(win, _state(win), beam_active(win), str((win._find_my_entity() or {}).get("active_weapon_name") or "?"),
              model.display_name(entity))
    found = descriptor(win, pid)
    if found is None:
        return None
    screen, w2s = ctx.screen, ctx.w2s
    width, height = screen.get_size()
    centre = w2s(found["wx"], found["wy"])
    here = w2s(win._local_x, win._local_y)
    per_unit = math.hypot(w2s(found["wx"] + 1000.0, found["wy"])[0] - centre[0], 0.0) / 1000.0
    radius = max(18.0, float(found.get("radius_w", 10.0)) * per_unit * 1.5 + 8.0)
    if not (-radius <= centre[0] <= width + radius and -radius <= centre[1] <= height + radius):
        return None
    active = beam_active(win)
    colour = RING_ACTIVE if active else RING
    if active:
        reach = math.hypot(centre[0] - here[0], centre[1] - here[1])
        if reach > radius + 4.0:
            ux, uy = (centre[0] - here[0]) / reach, (centre[1] - here[1]) / reach
            _dotted(screen, colour, here, (centre[0] - ux * (radius + 2.0), centre[1] - uy * (radius + 2.0)))
    pygame.draw.circle(screen, colour, (round(centre[0]), round(centre[1])), round(radius), 2)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        pygame.draw.line(screen, colour, (centre[0] + dx * (radius + 3), centre[1] + dy * (radius + 3)),
                         (centre[0] + dx * (radius + 10), centre[1] + dy * (radius + 10)), 2)
    fraction = model.shield_fraction(entity)
    bar_w = max(44, round(radius * 2))
    bar = pygame.Rect(round(centre[0] - bar_w / 2), round(centre[1] + radius + 14), bar_w, 5)
    pygame.draw.rect(screen, PLATE, bar.inflate(2, 2))
    fill = (90, 225, 110) if fraction > 0.6 else (240, 190, 60) if fraction > 0.3 else (240, 80, 70)
    pygame.draw.rect(screen, fill, (bar.x, bar.y, round(bar.w * fraction), bar.h))
    name = model.display_name(entity)
    label = _label(win, (f"BEAM > {name}" if active else f"HEAL TARGET  {name}"), colour)
    box = label.get_rect(midbottom=(round(centre[0]), round(centre[1] - radius - 12)))
    box.clamp_ip(screen.get_rect().inflate(-6, -6))
    pygame.draw.rect(screen, PLATE, box.inflate(6, 2))
    screen.blit(label, box.topleft)
    return box


# ── installing ───────────────────────────────────────────────────────────────

def install(window_cls) -> list:
    """Hook the window's ``_draw_turret_aim_overlay`` (a function runs after it). Goes on the window class, where range_rings and
    turret_arcs wrap it too: wrappers on one class chain in either install order. Idempotent; never raises."""
    if window_cls.__dict__.get("_support_target_installed"):
        return []
    import modloader
    problems = modloader.install_methods(window_cls, None, None, (), after={"_draw_turret_aim_overlay": after_draw})
    window_cls._support_target_installed = True
    return problems


# what test_mods_apply checks after every game update: (game module, game class, game method, the function that runs around it)
HOOKS = (("Client", "SolarSystemWindow", "_draw_turret_aim_overlay", "after_draw"),)
