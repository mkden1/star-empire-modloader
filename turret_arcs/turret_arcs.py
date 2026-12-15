"""turret_arcs.py - an ARC RANGE view on the Turret Layout window.

The Turret Layout draws each mount's firing arc as a small fan of one fixed size, lit one at a time under the cursor. This mod puts
a two-part switch, LAYOUT | ARC RANGE, in the corner of the layout's ship canvas. ARC RANGE replaces the canvas and the lists beside
it with a top-down view drawn TO SCALE: every loaded turret's arc at the reach the server reports for it (controllers and plugins
included), over rings of round distances, so you can see where the arcs overlap and where the ship has no cover at all.

  * the mouse wheel zooms (FIT puts it back); a tooltip at the cursor gives the damage per second of every turret that reaches
    the point under it, turret by turret, with its bearing and distance;
  * the list on the right names every turret with its reach; hover one to light its arc, click one to hide or show it
    (SHOW ALL brings them back), click its colour square to pick a colour for it (kept per ship, in turret_arcs.json);
  * mounts with no weapon have nothing to draw and are only counted.

In flight, the Turret Control panel's ARC OVERLAY switch ([P]) does more too: besides the game's short arc lines it draws every
loaded turret's arc out to its real range in that turret's colour, with the distance written on it (one label for the turrets
that share a reach), and the cursor gets the same damage tooltip (not over a panel; FLIGHT TIP in the arc view switches it off).

Everything is display: nothing is read or sent beyond the turret state the client already has, and LAYOUT is the game's own screen
untouched (drag and drop, controllers and Remove All work there as before). The hooks are total: an error switches the view off for
the session and the game's layout carries on. Off with STAR_EMPIRE_NO_TURRET_ARCS=1.

How it hooks in: ``install`` runs a function after the game's ``_draw_turret_layout`` (by name, no anchor in the game's text), which
paints over the layout's canvas and sidebar when ARC RANGE is up and draws the switch, and one after the game's
``_draw_turret_aim_overlay`` that draws the flight arcs; the clicks on the switch and the view's own controls are taken from the
frame's events before the game sees them (``filter_events``, one line in Client.py).
"""

from __future__ import annotations

import logging
import math
import os
import sys
import tempfile

import pygame

import turret_arcs_model as model
import turret_arcs_settings as cfg

logger = logging.getLogger(__name__)

ENV_OFF = "STAR_EMPIRE_NO_TURRET_ARCS"
VIEW_LAYOUT, VIEW_ARCS = "layout", "arcs"
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.3, 40.0, 1.2

PICKER_COLUMNS = 6

_failed = False


def _switch_off(where: str) -> None:
    global _failed
    if not _failed:
        _failed = True
        logger.exception("turret_arcs: switched off for this session (%s)", where)


def enabled() -> bool:
    return not _failed and not os.environ.get(ENV_OFF)


def reset_for_tests() -> None:
    global _failed
    _failed = False
    cfg.configure_for_tests(os.path.join(tempfile.gettempdir(), f"turret_arcs_test_{os.getpid()}.json"))


def _ship_type(win) -> str:
    try:
        return str((win._find_my_entity() or {}).get("ship_type") or "")
    except Exception:
        return ""


def colour_of(win, index: int) -> tuple:
    """The colour of a turret: the one picked for it on this ship, else the palette's (one hue per mount number)."""
    return cfg.colour_of(cfg.settings, _ship_type(win), index)


def set_colour(win, index: int, rgb) -> None:
    """Keep a turret's colour for this ship (``None``: back to the palette's) and save it."""
    cfg.update(cfg.with_colour(cfg.settings, _ship_type(win), index, rgb))


# ── state ────────────────────────────────────────────────────────────────────

def _state(win) -> dict:
    state = win.__dict__.get("_ta")
    if state is None:
        state = {"view": VIEW_LAYOUT, "zoom": 1.0, "hidden": set(), "scroll": 0, "armed": None,
                 "rects": {}, "rows": [], "canvas": None, "list": None, "text": {}, "ship": (None, None),
                 "swatches": [], "picker": None, "picker_rect": None, "picker_cells": [],
                 "tip_rect": None, "tip_rows": []}
        win.__dict__["_ta"] = state
    return state


def view_of(win) -> str:
    return _state(win)["view"]


def _palette(render_module) -> dict:
    def pick(name, default):
        return tuple(getattr(render_module, name, default))[:3]

    return {"plate": pick("_GM_PLATE_BG", (7, 11, 20)), "header": pick("_GM_HEADER_BG", (13, 21, 38)),
            "canvas": pick("_GM_CANVAS_BG", (5, 9, 18)), "steel": pick("_GM_STEEL", (56, 88, 138)),
            "steel_dim": pick("_GM_STEEL_DIM", (45, 80, 130)), "accent": pick("_GM_ACCENT", (95, 170, 255)),
            "text": pick("_GM_TEXT", (185, 215, 250)), "value": pick("_GM_VALUE", (228, 237, 250)),
            "caption": pick("_GM_CAPTION", (96, 128, 176)), "ok": pick("_GM_SUCCESS", (100, 230, 180)),
            "energy": pick("_GM_ENERGY", (240, 138, 26)), "hover": pick("_PS_CONTROL_HOV", (18, 42, 72)),
            "grid": pick("_GM_GRID", (24, 40, 68)), "lift": pick("_TURRET_ARC_HOVER", (255, 214, 72))}


_colours: dict = _palette(None)


# ── text ─────────────────────────────────────────────────────────────────────

def _font_size(win, base: int) -> int:
    try:
        import text_scale
        return text_scale.font_size(base, getattr(win, "_chat_font_scale", 1.0))
    except Exception:
        return base


def _text(win, state: dict, text: str, base_size: int, colour: tuple, bold: bool = True):
    """A rendered line, cached (the same lines come back every frame)."""
    size = _font_size(win, base_size)
    cache = state["text"]
    key = (text, size, tuple(colour), bold, getattr(win, "_uk", None))
    surface = cache.get(key)
    if surface is None:
        surface = win._instrument_font(size, bold=bold).render(text, True, colour)
        try:
            from gl_ui_renderer import mark_static_surface
            mark_static_surface(surface)
        except Exception:
            pass
        if len(cache) >= 600:
            cache.clear()
        cache[key] = surface
    return surface


def _fit_text(win, state: dict, text: str, base_size: int, max_w: int, bold: bool = False) -> str:
    """*text* cut with an ellipsis so it renders no wider than *max_w*."""
    if max_w <= 0:
        return ""
    if _text(win, state, text, base_size, (255, 255, 255), bold).get_width() <= max_w:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if _text(win, state, text[:middle] + "...", base_size, (255, 255, 255), bold).get_width() <= max_w:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "..." if low else ""


# ── where the layout's own parts are ─────────────────────────────────────────

def layout_rects(win, panel: pygame.Rect, header: pygame.Rect) -> "tuple[pygame.Rect, pygame.Rect]":
    """The ship canvas and the sidebar of the game's Turret Layout, worked out the way the game places them (it keeps neither
    on the window). The arc view fills the same two rectangles, so the switch sits in one place in both views."""
    s = win._s
    pad, gap = s(10), s(10)
    top = panel.y + header.h + pad
    height = panel.h - header.h - pad * 2
    sidebar_w = max(s(220), int(panel.w * 0.29))
    canvas_w = max(s(240), panel.w - sidebar_w - gap - pad * 2)
    if canvas_w + sidebar_w + gap + pad * 2 > panel.w:
        sidebar_w = max(s(170), panel.w - canvas_w - gap - pad * 2)
    canvas = pygame.Rect(panel.x + pad, top, canvas_w, height)
    sidebar = pygame.Rect(canvas.right + gap, top, max(1, panel.x + panel.w - pad - canvas.right - gap), height)
    return canvas, sidebar


def _release_game_controls(win) -> None:
    """While the arc view covers the layout, nothing under it may be clicked or dropped on: the game keeps the places of its
    own controls from its last draw, so they are emptied here (the game empties them itself on its next frame)."""
    win._turret_layout_hp_rects = {}
    win._turret_layout_item_rects = []
    win._turret_layout_context_rects = []
    win._turret_layout_turret_row_rects = []
    win._turret_layout_turrets_toggle_rect = None
    win._turret_layout_turrets_viewport_rect = None
    win._turret_layout_context = None
    win._turret_layout_drag_item = None


# ── drawing ──────────────────────────────────────────────────────────────────

def after_draw_turret_layout(self, *args, **kwargs) -> None:
    """Runs after the game's ``_draw_turret_layout``: the switch, and the arc view over the game's canvas when it is up."""
    if not enabled():
        return
    try:
        draw(self, args[0] if args else None, pygame.mouse.get_pos())
    except Exception:
        _switch_off("after_draw_turret_layout()")


def draw(win, ctx, mouse) -> None:
    state = _state(win)
    state["last_rows"] = state["rows"]               # last frame's list rows: where the cursor was over them
    state["rects"], state["rows"], state["canvas"], state["list"] = {}, [], None, None
    state["swatches"], state["picker_rect"], state["picker_cells"], state["tip_rect"] = [], None, [], None
    panel = getattr(win, "_turret_layout_panel_rect", None)
    header = getattr(win, "_turret_layout_header_rect", None)
    hardpoints = list(getattr(win, "_turret_state", {}).get("hardpoints", []) or [])
    if not getattr(win, "_turret_layout_open", False) or panel is None or header is None or not hardpoints:
        state["picker"] = None
        return
    if state["view"] != VIEW_ARCS:
        state["picker"] = None
    screen = ctx.screen
    canvas, sidebar = layout_rects(win, panel, header)
    if state["view"] == VIEW_ARCS:
        _release_game_controls(win)
        _draw_arcs(win, state, screen, canvas, sidebar, hardpoints, mouse)
    _draw_switch(win, state, screen, canvas, mouse)
    pending, state["pending_tip"] = state.get("pending_tip"), None
    if pending is not None and state["view"] == VIEW_ARCS:
        picker = state["picker_rect"]
        if (not (picker is not None and picker.collidepoint(mouse))
                and not any(rect.collidepoint(mouse) for rect in state["rects"].values())):
            _arc_tooltip(win, state, screen, canvas, mouse, pending[0], pending[1])


def _button(win, state, screen, rect, label, active, hot, colours):
    fill = colours["hover"] if (active or hot) else colours["header"]
    border = colours["accent"] if active else (colours["value"] if hot else colours["steel_dim"])
    pygame.draw.rect(screen, fill, rect)
    pygame.draw.rect(screen, border, rect, 1)
    text = _text(win, state, label, 11, colours["value"] if (active or hot) else colours["caption"])
    screen.blit(text, (rect.x + (rect.w - text.get_width()) // 2, rect.y + (rect.h - text.get_height()) // 2))


def _draw_switch(win, state, screen, canvas, mouse) -> None:
    """LAYOUT | ARC RANGE in the canvas's top right corner (and FIT beside it in the arc view)."""
    s, c = win._s, _colours
    compact = canvas.w < s(520)
    labels = (("LAYOUT", "layout"), ("ARCS" if compact else "ARC RANGE", "arcs"))
    height = s(24)
    rects = {}
    right = canvas.right - s(8)
    for label, key in reversed(labels):
        width = _text(win, state, label, 11, c["value"]).get_width() + s(20)
        rects[key] = pygame.Rect(right - width, canvas.y + s(6), width, height)
        right -= width - 1
    for label, key in labels:
        _button(win, state, screen, rects[key], label, state["view"] == key, rects[key].collidepoint(mouse), c)
    if state["view"] == VIEW_ARCS:
        width = _text(win, state, "FIT", 11, c["value"]).get_width() + s(18)
        rects["fit"] = pygame.Rect(rects["layout"].x - s(8) - width, rects["layout"].y, width, height)
        _button(win, state, screen, rects["fit"], "FIT", False, rects["fit"].collidepoint(mouse), c)
    state["rects"].update(rects)


def _ship_surface(win, state, size_px: int):
    """The ship's picture scaled so its long side is *size_px*, or None when the game has none for this ship."""
    me = win._find_my_entity() or {}
    ship_type = str(me.get("ship_type", "azz01_shuttle"))
    ship_image = str(me.get("ship_image", "") or "")
    raw = win._ship_img_for(ship_type, ship_image)
    if raw is None:
        return None
    native_w, native_h = raw.get_size()
    scale = size_px / max(1, native_w, native_h)
    size = (max(1, int(native_w * scale)), max(1, int(native_h * scale)))
    key = (ship_type, ship_image, size)
    cached_key, surface = state["ship"]
    if cached_key != key:
        surface = pygame.transform.smoothscale(raw, size)
        surface.set_alpha(218)
        state["ship"] = (key, surface)
    return surface


def _ship_radius(win) -> float:
    try:
        return max(1.0, float((win._find_my_entity() or {}).get("radius", 64) or 64))
    except (TypeError, ValueError):
        return 64.0


def _clip(screen, rect):
    previous = screen.get_clip()
    screen.set_clip(rect)
    return previous


def _draw_wedge(layer, mount, origin_offset, centre, scale, colour, fill_alpha, edge_alpha, edge_w) -> None:
    ox, oy = origin_offset
    if mount.full_circle:
        (cx, cy), radius = model.circle_of(mount, centre, scale)
        position = (round(cx - ox), round(cy - oy))
        radius = max(1, round(radius))
        pygame.draw.circle(layer, (*colour, fill_alpha), position, radius)
        pygame.draw.circle(layer, (*colour, edge_alpha), position, radius, edge_w)
        return
    points = [(x - ox, y - oy) for x, y in model.wedge_points(mount, centre, scale)]
    if len(points) >= 3:
        pygame.draw.polygon(layer, (*colour, fill_alpha), points)
        pygame.draw.lines(layer, (*colour, edge_alpha), False, [points[1], points[0], points[-1]], edge_w)
        # The far edge too, so the reach shows as a curve and not only as the two sides.
        pygame.draw.lines(layer, (*colour, edge_alpha), False, points[1:], edge_w)


def _arcs_layer(state: dict, canvas: pygame.Rect, centre, scale: float, visible: list, lifted, colours: dict):
    """The arcs of every shown turret on one transparent layer the size of the canvas, each one blended over the others (a
    drawing call writes alpha instead of blending it, so every arc is drawn on its own scratch layer first). Kept until the
    scale, the shown turrets, the lit one or the turrets themselves change: the cursor moving over the canvas costs a blit."""
    key = (canvas.size, round(scale, 9), tuple(visible), lifted, tuple(colours[mount.index] for mount in visible))
    if state.get("layer_key") == key:
        return state["layer"]
    layer = pygame.Surface(canvas.size, pygame.SRCALPHA)
    scratch = pygame.Surface(canvas.size, pygame.SRCALPHA)
    for mount in visible:
        if lifted is None:
            fill, edge, width = 30, 170, 1
        elif mount.index == lifted:
            fill, edge, width = 100, 255, 2
        else:
            fill, edge, width = 10, 60, 1
        if mount.full_circle:
            fill = max(6, fill // 2)               # a ring around the ship tints everything inside it: keep it faint
        scratch.fill((0, 0, 0, 0))
        _draw_wedge(scratch, mount, canvas.topleft, centre, scale, colours[mount.index], fill, edge, width)
        layer.blit(scratch, (0, 0))
    state["layer_key"], state["layer"] = key, layer
    return layer


def _draw_arcs(win, state, screen, canvas, sidebar, hardpoints, mouse) -> None:
    s, c = win._s, _colours
    mounts, skipped = model.mounts_from(hardpoints)
    by_index = {mount.index: mount for mount in mounts}
    hidden = state["hidden"]
    visible = [mount for mount in mounts if mount.index not in hidden]
    colours = {mount.index: colour_of(win, mount.index) for mount in mounts}

    pygame.draw.rect(screen, c["plate"], pygame.Rect(canvas.x, canvas.y, sidebar.right - canvas.x, canvas.h))

    # The legend row under the cursor lights its arc; failing that, nothing is lifted.
    lifted = next((index for index, rect in state.get("last_rows", ()) if rect.collidepoint(mouse)), None)

    # --- canvas ---
    pygame.draw.rect(screen, c["canvas"], canvas)
    pygame.draw.rect(screen, c["steel"], canvas, 1)
    pygame.draw.line(screen, c["accent"], (canvas.x + 1, canvas.y + 1), (canvas.right - 2, canvas.y + 1), 1)
    centre = (canvas.centerx, canvas.centery)
    scale = model.fit_scale(mounts, canvas.w, canvas.h) * state["zoom"]
    state["canvas"] = canvas
    previous = _clip(screen, canvas)

    pygame.draw.line(screen, c["steel_dim"], (canvas.centerx, canvas.y + 1), (canvas.centerx, canvas.bottom - 2), 1)
    pygame.draw.line(screen, c["steel_dim"], (canvas.x + 1, canvas.centery), (canvas.right - 2, canvas.centery), 1)
    step = model.ring_step(scale, min_pixels=s(70))
    reach_px = math.hypot(canvas.w, canvas.h)
    ring = 1
    while ring * step * scale <= reach_px and ring <= 60:
        radius = round(ring * step * scale)
        pygame.draw.circle(screen, c["grid"], centre, radius, 1)
        label = _text(win, state, model.short_units(ring * step), 10, c["caption"], bold=False)
        if canvas.y + label.get_height() < centre[1] - radius < canvas.bottom:
            screen.blit(label, (centre[0] + s(4), centre[1] - radius - label.get_height() - 1))
        ring += 1

    screen.blit(_arcs_layer(state, canvas, centre, scale, visible, lifted, colours), canvas.topleft)

    # The ship, nose up, at the scale of the arcs (never smaller than a mark you can find).
    diameter = max(s(22), int(_ship_radius(win) * 2 * scale))
    picture = _ship_surface(win, state, diameter)
    if picture is not None:
        screen.blit(picture, picture.get_rect(center=centre))
    else:
        r = max(s(10), diameter // 2)
        pygame.draw.polygon(screen, c["steel"], [(centre[0], centre[1] - r), (centre[0] - r // 2, centre[1] + r),
                                                 (centre[0] + r // 2, centre[1] + r)], 1)
    for mount in visible:
        mx, my = model.to_screen(mount.x, mount.y, centre, scale)
        pygame.draw.circle(screen, colours[mount.index], (round(mx), round(my)), 2)
    placed: list = []
    for mount in visible:
        lx, ly = model.label_point(mount, centre, scale, inset=s(9))
        if not canvas.collidepoint(lx, ly):
            continue
        label = _text(win, state, str(mount.index), 11, colours[mount.index])
        box = label.get_rect(center=(round(lx), round(ly)))
        for _try in range(6):                       # two numbers on one spot (a mirrored pair): slide this one aside
            if not any(box.inflate(2, 2).colliderect(other) for other in placed):
                break
            box.x += box.w + 2
        placed.append(box)
        shade = _text(win, state, str(mount.index), 11, (0, 0, 0))
        for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            screen.blit(shade, (box.x + dx, box.y + dy))
        screen.blit(label, box.topleft)

    tip = None
    if canvas.collidepoint(mouse):
        forward, right = model.to_world(mouse[0], mouse[1], centre, scale)
        bearing, distance = model.bearing_and_distance(forward, right)
        tip = (bearing, distance, model.covering(visible, forward, right))
        pygame.draw.circle(screen, c["value"], mouse, s(3), 1)
    screen.set_clip(previous)

    screen.blit(_text(win, state, "TURRET ARC RANGE  (TO SCALE)", 11, c["caption"]), (canvas.x + s(8), canvas.y + s(7)))
    fore = _text(win, state, "FORE", 10, c["caption"], bold=False)
    screen.blit(fore, (canvas.centerx - fore.get_width() // 2, canvas.y + s(4)))
    note = _text(win, state, f"rings every {model.short_units(step)}  -  wheel zooms", 10, c["caption"], bold=False)
    screen.blit(note, (canvas.x + s(8), canvas.y + s(22)))
    if not mounts:
        empty = _text(win, state, "No turret has a weapon fitted.", 13, c["caption"])
        screen.blit(empty, (canvas.centerx - empty.get_width() // 2, canvas.centery + s(40)))

    _draw_legend(win, state, screen, sidebar, mounts, by_index, skipped, hidden, lifted, mouse, colours)
    _draw_flight_tip_button(win, state, screen, canvas, mouse)
    _draw_picker(win, state, screen, canvas, sidebar, mouse, colours)
    state["pending_tip"] = (tip, colours) if tip is not None else None       # drawn last, over the switch buttons too


def _arc_tooltip(win, state, screen, canvas, mouse, tip, colours) -> None:
    """What the cursor is over in the arc view: the damage of the turrets that reach it, turret by turret."""
    c = _colours
    bearing, distance, hits = tip
    sub = f"{bearing:.0f} deg   {model.units(distance)} out"
    if hits:
        rows, more = model.tip_rows(hits)
        head = f"{model.dps_text(sum(mount.dps for mount in hits))} dps  -  {len(hits)} turret{'s' if len(hits) != 1 else ''}"
        head_colour = c["ok"]
    else:
        rows, more, head, head_colour = [], 0, "no turret reaches here", c["energy"]
    state["tip_rect"] = _draw_tooltip(win, state, screen, mouse, canvas, head, head_colour, sub, rows, more, colours)


def _draw_tooltip(win, state, screen, mouse, bounds, head, head_colour, sub, rows, more, colours) -> pygame.Rect:
    """A box beside the cursor, kept inside *bounds*: the damage ``head`` (and ``sub`` under it), then a line for each turret in
    *rows* (index, name, dps) behind its colour square. Opaque, so it costs one fill. Returns where it was drawn."""
    s, c = win._s, _colours
    pad, gap, swatch, line_h = s(7), s(8), s(8), s(15)
    head_s = _text(win, state, head, 13, head_colour)
    sub_s = _text(win, state, sub, 11, c["caption"], bold=False) if sub else None
    lines = []
    for index, name, dps in rows:
        lines.append((index, _text(win, state, f"#{index}", 11, c["value"]),
                      _text(win, state, _fit_text(win, state, name, 11, s(150)), 11, c["text"], bold=False),
                      _text(win, state, model.dps_text(dps), 11, c["value"])))
    more_s = _text(win, state, f"+{more} more", 11, c["caption"], bold=False) if more else None
    tag_w = max((line[1].get_width() for line in lines), default=0)
    name_w = max((line[2].get_width() for line in lines), default=0)
    value_w = max((line[3].get_width() for line in lines), default=0)
    table_w = swatch + gap // 2 + tag_w + gap // 2 + name_w + gap + value_w if lines else 0
    inner_w = max(head_s.get_width(), sub_s.get_width() if sub_s else 0, table_w, more_s.get_width() if more_s else 0)
    inner_h = head_s.get_height() + (sub_s.get_height() if sub_s else 0) + s(4) * bool(lines) + line_h * len(lines) \
        + (more_s.get_height() if more_s else 0)
    box = pygame.Rect(0, 0, inner_w + pad * 2, inner_h + pad * 2)
    box.topleft = (mouse[0] + s(16), mouse[1] + s(18))
    if box.right > bounds.right - 4:
        box.right = mouse[0] - s(12)
    if box.bottom > bounds.bottom - 4:
        box.bottom = mouse[1] - s(10)
    box.clamp_ip(bounds.inflate(-8, -8))
    pygame.draw.rect(screen, (8, 12, 20), box)
    pygame.draw.rect(screen, c["steel"], box, 1)
    x, y = box.x + pad, box.y + pad
    screen.blit(head_s, (x, y))
    y += head_s.get_height()
    if sub_s is not None:
        screen.blit(sub_s, (x, y))
        y += sub_s.get_height()
    if lines:
        y += s(4)
    for index, tag, name, value in lines:
        pygame.draw.rect(screen, colours.get(index, c["value"]), (x, y + (line_h - swatch) // 2, swatch, swatch))
        screen.blit(tag, (x + swatch + gap // 2, y + (line_h - tag.get_height()) // 2))
        screen.blit(name, (x + swatch + gap // 2 + tag_w + gap // 2, y + (line_h - name.get_height()) // 2))
        screen.blit(value, (box.right - pad - value.get_width(), y + (line_h - value.get_height()) // 2))
        y += line_h
    if more_s is not None:
        screen.blit(more_s, (x, y))
    return box


def _draw_flight_tip_button(win, state, screen, canvas, mouse) -> None:
    """FLIGHT TIP: ON / OFF in the canvas's bottom right corner: whether the cursor gets the damage tooltip in flight."""
    s, c = win._s, _colours
    on = bool(cfg.settings.get("flight_tooltip", True))
    label = f"FLIGHT TIP: {'ON' if on else 'OFF'}"
    width = _text(win, state, "FLIGHT TIP: OFF", 11, c["value"]).get_width() + s(18)
    rect = pygame.Rect(canvas.right - s(8) - width, canvas.bottom - s(8) - s(24), width, s(24))
    state["rects"]["tip"] = rect
    _button(win, state, screen, rect, label, on, rect.collidepoint(mouse), c)


def _draw_picker(win, state, screen, canvas, sidebar, mouse, colours) -> None:
    """The colour picker of the turret whose colour square was clicked: a grid of colours and DEFAULT, beside the list."""
    index = state["picker"]
    if index is None:
        return
    row = next((rect for number, rect in state["rows"] if number == index), None)
    if row is None:                                   # scrolled away or hidden by a changed fit
        state["picker"] = None
        return
    s, c = win._s, _colours
    cell, gap, pad = s(20), s(4), s(8)
    palette = cfg.PICKER_COLOURS
    rows_n = (len(palette) + PICKER_COLUMNS - 1) // PICKER_COLUMNS
    title = _text(win, state, f"COLOUR  #{index}", 11, c["caption"])
    default_h = s(22)
    width = pad * 2 + PICKER_COLUMNS * cell + (PICKER_COLUMNS - 1) * gap
    height = pad + title.get_height() + s(6) + rows_n * cell + (rows_n - 1) * gap + s(8) + default_h + pad
    box = pygame.Rect(sidebar.x - width - s(6), row.y - s(4), width, height)
    box.left = max(canvas.x + s(4), box.left)
    box.top = max(canvas.y + s(4), min(box.top, canvas.bottom - height - s(4)))
    state["picker_rect"] = box
    pygame.draw.rect(screen, (8, 12, 20), box)
    pygame.draw.rect(screen, c["steel"], box, 1)
    screen.blit(title, (box.x + pad, box.y + pad))
    top = box.y + pad + title.get_height() + s(6)
    current = tuple(colours.get(index, ()))
    cells = []
    for position, colour in enumerate(palette):
        rect = pygame.Rect(box.x + pad + (position % PICKER_COLUMNS) * (cell + gap),
                           top + (position // PICKER_COLUMNS) * (cell + gap), cell, cell)
        pygame.draw.rect(screen, colour, rect)
        if tuple(colour) == current:
            pygame.draw.rect(screen, (255, 255, 255), rect, 2)
        elif rect.collidepoint(mouse):
            pygame.draw.rect(screen, c["value"], rect, 1)
        cells.append((rect, tuple(colour)))
    default = pygame.Rect(box.x + pad, top + rows_n * (cell + gap) - gap + s(8), box.w - pad * 2, default_h)
    _button(win, state, screen, default, "DEFAULT", False, default.collidepoint(mouse), c)
    cells.append((default, None))
    state["picker_cells"] = cells


def _draw_legend(win, state, screen, sidebar, mounts, by_index, skipped, hidden, lifted, mouse, colours) -> None:
    s, c = win._s, _colours
    pygame.draw.rect(screen, c["header"], sidebar)
    pygame.draw.rect(screen, c["steel"], sidebar, 1)
    x, y = sidebar.x + s(8), sidebar.y + s(8)
    screen.blit(_text(win, state, "TURRETS", 11, c["caption"]), (x, y))
    if hidden:
        width = _text(win, state, "SHOW ALL", 11, c["value"]).get_width() + s(16)
        button = pygame.Rect(sidebar.right - s(8) - width, sidebar.y + s(5), width, s(22))
        state["rects"]["all"] = button
        _button(win, state, screen, button, "SHOW ALL", False, button.collidepoint(mouse), c)
    y += s(24)

    detail_h = s(74)
    list_rect = pygame.Rect(sidebar.x + 1, y, sidebar.w - 2, max(s(30), sidebar.bottom - detail_h - s(6) - y))
    state["list"] = list_rect
    row_h = s(22)
    content_h = row_h * len(mounts)
    state["scroll"] = max(0, min(max(0, content_h - list_rect.h), state["scroll"]))
    previous = _clip(screen, list_rect)
    for position, mount in enumerate(mounts):
        row = pygame.Rect(list_rect.x, list_rect.y + position * row_h - state["scroll"], list_rect.w, row_h)
        if row.bottom < list_rect.y or row.y > list_rect.bottom:
            continue
        shown = mount.index not in hidden
        in_list = list_rect.collidepoint(mouse)
        hot = in_list and row.collidepoint(mouse)
        if hot:
            pygame.draw.rect(screen, c["hover"], row)
        state["rows"].append((mount.index, row.clip(list_rect)))
        colour = colours[mount.index]
        box = pygame.Rect(row.x + s(8), row.y + (row_h - s(12)) // 2, s(12), s(12))
        swatch = box.inflate(s(6), s(6)).clip(list_rect)
        if swatch.h > 0:
            state["swatches"].append((mount.index, swatch))
        if shown:
            pygame.draw.rect(screen, colour, box)
        else:
            pygame.draw.rect(screen, colour, box, 1)
        if in_list and swatch.collidepoint(mouse):
            pygame.draw.rect(screen, c["value"], box.inflate(4, 4), 1)
        tone = c["value"] if shown else c["caption"]
        tag = "PD " if mount.point_defense else ""
        head = _text(win, state, f"#{mount.index} {tag}", 12, tone)
        screen.blit(head, (box.right + s(8), row.y + (row_h - head.get_height()) // 2))
        reach = _text(win, state, model.units(mount.reach), 12, tone, bold=False)
        reach_x = row.right - reach.get_width() - s(8)
        screen.blit(reach, (reach_x, row.y + (row_h - reach.get_height()) // 2))
        name_x = box.right + s(8) + head.get_width()
        name = _fit_text(win, state, mount.name, 12, reach_x - name_x - s(8))
        label = _text(win, state, name, 12, tone, bold=False)
        screen.blit(label, (name_x, row.y + (row_h - label.get_height()) // 2))
    screen.set_clip(previous)

    # The detail box: the lit turret, or the totals.
    box = pygame.Rect(sidebar.x + s(6), sidebar.bottom - detail_h - s(4), sidebar.w - s(12), detail_h)
    pygame.draw.line(screen, c["steel_dim"], (box.x, box.y - 2), (box.right, box.y - 2), 1)
    mount = by_index.get(lifted)
    if mount is not None:
        arc = "360 deg" if mount.full_circle else f"{mount.span:.0f} deg wide"
        lines = [(f"#{mount.index}  {mount.name}", c["value"], True),
                 (f"reach {model.units(mount.reach)}   arc {arc}", c["text"], False),
                 (f"facing {mount.facing:.0f} deg   {model.dps_text(mount.dps)} dps", c["text"], False)]
    else:
        far = model.reach_of(mounts)
        lines = [(f"{len(mounts)} turrets drawn" + (f", {skipped} mounts empty" if skipped else ""), c["value"], True),
                 (f"farthest edge {model.units(far)}", c["text"], False),
                 ("hover a turret to light its arc,", c["caption"], False),
                 ("click it to hide it, its square to colour it", c["caption"], False)]
    line_y = box.y + s(2)
    for text, colour, bold in lines:
        fitted = _fit_text(win, state, text, 12, box.w, bold)
        surface = _text(win, state, fitted, 12, colour, bold)
        screen.blit(surface, (box.x, line_y))
        line_y += surface.get_height() + 1


# ── the flight view ──────────────────────────────────────────────────────────

WORLD_COLOUR_OFF = (80, 80, 80)                    # a turret that is switched off


def world_colour(win, index: int, powered: bool = True) -> tuple:
    """The colour of a turret's arc in flight: its own colour, a little dimmer than in the arc view (the game's own lines stay
    the brightest thing on the screen), grey when the turrets are switched off."""
    if not powered:
        return WORLD_COLOUR_OFF
    red, green, blue = colour_of(win, index)
    return red * 4 // 5, green * 4 // 5, blue * 4 // 5


def _world_label(win, text: str, colour: tuple):
    cache = win.__dict__.setdefault("_ta_world_labels", {})
    key = (text, colour)
    surface = cache.get(key)
    if surface is None:
        surface = win._F(11, True).render(text, True, colour)
        try:
            from gl_ui_renderer import mark_static_surface
            mark_static_surface(surface)
        except Exception:
            pass
        if len(cache) >= 64:
            cache.clear()
        cache[key] = surface
    return surface


def after_draw_aim_overlay(self, *args, **kwargs) -> None:
    """Runs after the game's ``_draw_turret_aim_overlay`` (the arc lines ARC OVERLAY [P] switches on): the arcs to full range."""
    if not enabled():
        return
    try:
        draw_world(self, args[0] if args else None)
    except Exception:
        _switch_off("after_draw_aim_overlay()")


def draw_world(win, ctx) -> "list | None":
    """Every loaded turret's arc out to its real range, in the flight view. When the game draws its own overlay and not
    while docked: the same two conditions; the same hull-offset-turned-with-the-ship place for each mount. Returns the
    rectangles of the labels it wrote (None when it drew nothing)."""
    if ctx is None or not getattr(win, "_show_turret_overlay", False) or getattr(win, "_station_overlay", None) is not None:
        return
    _state(win)["tip_rect"] = None
    if win._find_my_entity() is None:
        return
    turret_state = getattr(win, "_turret_state", None) or {}
    mounts, _skipped = model.mounts_from(turret_state.get("hardpoints", []))
    if not mounts:
        return
    screen, w2s = ctx.screen, ctx.w2s
    width, height = screen.get_size()
    ship_x, ship_y, ship_angle = win._local_x, win._local_y, win._local_angle
    here = w2s(ship_x, ship_y)
    there = w2s(ship_x + 1000.0, ship_y)
    pixels_per_unit = math.hypot(there[0] - here[0], there[1] - here[1]) / 1000.0
    if pixels_per_unit <= 0.0:
        return
    powered = bool(turret_state.get("turrets_enabled", True))
    sharing: dict = {}
    for mount in mounts:
        sharing[round(mount.reach)] = sharing.get(round(mount.reach), 0) + 1
    labelled: set = set()
    placed: list = []
    for mount in mounts:
        origin = w2s(*model.hardpoint_world(ship_x, ship_y, ship_angle, mount.x, mount.y))
        radius = mount.reach * pixels_per_unit
        if radius < 4.0:
            continue
        colour = world_colour(win, mount.index, powered)
        start = ship_angle + mount.facing + (0.0 if mount.full_circle else mount.lo)
        end = start + (360.0 if mount.full_circle else mount.span)
        if mount.full_circle:
            if not model.circle_on_screen(origin, radius, width, height):
                continue
            pygame.draw.lines(screen, colour, True, model.sweep_points(origin, radius, start, end)[:-1], 1)
        else:
            points = model.sweep_points(origin, radius, start, end)
            for edge in (points[0], points[-1]):
                pygame.draw.line(screen, colour, origin, edge, 1)
            if model.circle_on_screen(origin, radius, width, height):
                pygame.draw.lines(screen, colour, False, points, 1)
        key = round(mount.reach)
        if key in labelled:
            continue
        labelled.add(key)
        text = model.units(mount.reach) + (f" x{sharing[key]}" if sharing[key] > 1 else "")
        _place_world_label(win, screen, mount, origin, radius, start, end, text,
                           colour if powered else (130, 130, 130), placed)
    _world_tooltip(win, screen, mounts, here, pixels_per_unit, ship_angle, powered)
    return placed


def _pointer_blocked(win, mouse) -> bool:
    """Is the cursor over something of the game's other than the world (a panel, a window, the map)? Then no tooltip."""
    try:
        if getattr(win, "_galaxy_map_open", False):
            return True
        manager = getattr(win, "_gui_windows", None)
        return bool(manager is not None and manager.route_pointer(mouse).blocked)
    except Exception:
        return False


def _world_tooltip(win, screen, mounts, here, pixels_per_unit, ship_angle, powered) -> None:
    """The damage of the turrets that reach the point under the cursor, in the flight view (nothing where none do)."""
    state = _state(win)
    state["tip_rect"], state["tip_rows"] = None, []
    if not cfg.settings.get("flight_tooltip", True):
        return
    mouse = pygame.mouse.get_pos()
    if _pointer_blocked(win, mouse):
        return
    forward, right = model.ship_frame(ship_angle, (mouse[0] - here[0]) / pixels_per_unit,
                                      (mouse[1] - here[1]) / pixels_per_unit)
    hits = model.covering(mounts, forward, right)
    if not hits:
        return
    c = _colours
    rows, more = model.tip_rows(hits)
    head = f"{model.dps_text(sum(mount.dps for mount in hits))} dps" + ("" if powered else "  (turrets off)")
    sub = f"{len(hits)} turret{'s' if len(hits) != 1 else ''}"
    colours = {mount.index: colour_of(win, mount.index) for mount in hits}
    state["tip_rect"] = _draw_tooltip(win, state, screen, mouse, screen.get_rect(), head,
                                      c["ok"] if powered else c["caption"], sub, rows, more, colours)
    state["tip_rows"] = [row[0] for row in rows]


def _place_world_label(win, screen, mount, origin, radius, start, end, text, colour, placed) -> None:
    """Write the reach on the arc where it shows: the middle of the far edge, else the nearest bit of it that is on screen and
    clear of the labels already written; failing that (the arc is off screen, the usual case when zoomed in) at the screen's
    edge along the arc's centre line, marked with '>' to say it goes on."""
    width, height = screen.get_size()
    margin = 6
    middle = start if mount.full_circle else (start + end) / 2.0
    headings = [middle + offset for offset in _LABEL_SWEEP if mount.full_circle or start <= middle + offset <= end]

    def put(label, x, y) -> bool:
        box = pygame.Rect(int(x - label.get_width() / 2), int(y - label.get_height() - 3), label.get_width(), label.get_height())
        if (box.left < margin or box.top < margin or box.right > width - margin or box.bottom > height - margin
                or box.inflate(10, 6).collidelist(placed) != -1):
            return False
        pygame.draw.rect(screen, (8, 12, 18), box.inflate(6, 2))
        screen.blit(label, box.topleft)
        placed.append(box)
        return True

    label = _world_label(win, text, colour)
    for heading in headings:
        dx, dy = model.heading(heading)
        if put(label, origin[0] + dx * radius, origin[1] + dy * radius):
            return
    if not (margin <= origin[0] <= width - margin and margin <= origin[1] <= height - margin):
        return
    onward = _world_label(win, text + " >", colour)
    for heading in headings:
        dx, dy = model.heading(heading)
        reach = _ray_inside(origin, dx, dy, margin + onward.get_width() // 2, margin + onward.get_height() + 3,
                            width - margin - onward.get_width() // 2, height - margin, radius)
        if reach > 30.0 and put(onward, origin[0] + dx * reach, origin[1] + dy * reach):
            return


def _ray_inside(origin, dx, dy, left, top, right, bottom, limit) -> float:
    """How far (at most *limit*) a ray from *origin* along the unit vector (dx, dy) stays inside the rectangle."""
    far = limit
    for start, step, low, high in ((origin[0], dx, left, right), (origin[1], dy, top, bottom)):
        if step > 1e-9:
            far = min(far, (high - start) / step)
        elif step < -1e-9:
            far = min(far, (low - start) / step)
    return max(0.0, far)


# where on an arc to try a label, in degrees from its middle: the middle first, then alternately to either side
_LABEL_SWEEP = (0.0,) + tuple(sign * step for step in range(10, 181, 10) for sign in (1.0, -1.0))


# ── the clicks ───────────────────────────────────────────────────────────────

def _target_at(state: dict, pos) -> "tuple | None":
    """What a press at *pos* lands on: ``("switch", "layout" | "arcs" | "fit" | "all" | "tip")``, ``("swatch", mount index)`` (the
    colour square), ``("row", mount index)``, ``("pick", colour | None)`` (a colour of the open picker; None = DEFAULT) or
    ``("picker", None)`` (the picker's own background: it takes the press and does nothing)."""
    picker = state["picker_rect"]
    if state["picker"] is not None and picker is not None and picker.collidepoint(pos):
        for rect, colour in state["picker_cells"]:
            if rect.collidepoint(pos):
                return ("pick", colour)
        return ("picker", None)
    for name in ("layout", "arcs", "fit", "all", "tip"):
        rect = state["rects"].get(name)
        if rect is not None and rect.collidepoint(pos):
            return ("switch", name)
    if state["view"] == VIEW_ARCS:
        for index, rect in state["swatches"]:
            if rect.collidepoint(pos):
                return ("swatch", index)
        for index, rect in state["rows"]:
            if rect.collidepoint(pos):
                return ("row", index)
    return None


def _activate(win, state: dict, target: tuple) -> None:
    kind, what = target
    if kind == "switch":
        if what in (VIEW_LAYOUT, VIEW_ARCS):
            if state["view"] != what:
                state["view"] = what
                state["scroll"] = 0
                win._turret_layout_context = None       # a menu or a carried item from the other view means nothing in this one
                win._turret_layout_drag_item = None
        elif what == "fit":
            state["zoom"] = 1.0
        elif what == "all":
            state["hidden"].clear()
        elif what == "tip":
            cfg.update({**cfg.settings, "flight_tooltip": not cfg.settings.get("flight_tooltip", True)})
    elif kind == "row":
        state["hidden"] ^= {what}
    elif kind == "swatch":
        state["picker"] = None if state["picker"] == what else what
    elif kind == "pick":
        if state["picker"] is not None:
            set_colour(win, state["picker"], what)
        state["picker"] = None


def filter_events(win, events):
    """The frame's events, minus the presses on the switch and on the arc view's own controls and the wheel over them (the game
    never sees them). Acts when the mouse is released on what it went down on. Total."""
    if not enabled() or not getattr(win, "_turret_layout_open", False):
        return events
    try:
        state = _state(win)
        kept = []
        for event in events:
            kind = event.type
            if kind == pygame.MOUSEBUTTONDOWN and getattr(event, "button", 0) == 1:
                target = _target_at(state, event.pos)
                if (state["picker"] is not None and (target is None or target[0] not in ("pick", "picker"))
                        and target != ("swatch", state["picker"])):
                    state["picker"] = None                 # a press anywhere else puts the picker away
                if target is not None:
                    state["armed"] = target
                    continue
            elif kind == pygame.MOUSEBUTTONUP and getattr(event, "button", 0) == 1 and state["armed"] is not None:
                armed, state["armed"] = state["armed"], None
                if _target_at(state, event.pos) == armed:
                    _activate(win, state, armed)
                continue
            elif kind == pygame.MOUSEWHEEL and state["view"] == VIEW_ARCS:
                pos = pygame.mouse.get_pos()
                canvas, listing = state["canvas"], state["list"]
                if canvas is not None and canvas.collidepoint(pos):
                    state["zoom"] = max(ZOOM_MIN, min(ZOOM_MAX, state["zoom"] * ZOOM_STEP ** event.y))
                    continue
                if listing is not None and listing.collidepoint(pos):
                    state["scroll"] = max(0, state["scroll"] - event.y * win._s(22))
                    continue
            kept.append(event)
        return kept
    except Exception:
        _switch_off("filter_events()")
        return events


# ── installing ───────────────────────────────────────────────────────────────

def install(render_mixin_cls, window_cls=None) -> list:
    """Hook the game's ``_draw_turret_layout`` (a function runs after it) and, given the window class, its
    ``_draw_turret_aim_overlay``. That one goes on the window class and not on the mixin because range_rings wraps it there:
    two wrappers on one class chain in either install order, while one on the mixin would be skipped by a wrapper on the
    window class that captured the mixin's method before it. Idempotent; never raises."""
    global _colours
    import modloader
    problems: list = []
    if not render_mixin_cls.__dict__.get("_turret_arcs_installed"):
        cfg.load()
        _colours = _palette(sys.modules.get(render_mixin_cls.__module__))
        problems += modloader.install_methods(render_mixin_cls, None, None, (),
                                              after={"_draw_turret_layout": after_draw_turret_layout})
        render_mixin_cls._turret_arcs_installed = True
    if window_cls is not None and not window_cls.__dict__.get("_turret_arcs_world_installed"):
        problems += modloader.install_methods(window_cls, None, None, (),
                                              after={"_draw_turret_aim_overlay": after_draw_aim_overlay})
        window_cls._turret_arcs_world_installed = True
    return problems


# what test_mods_apply checks after every game update: (game module, game class, game method, the function that runs around it)
HOOKS = (("render_mixin", "RenderMixin", "_draw_turret_layout", "after_draw_turret_layout"),
         ("Client", "SolarSystemWindow", "_draw_turret_aim_overlay", "after_draw_aim_overlay"))
