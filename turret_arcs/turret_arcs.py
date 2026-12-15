"""turret_arcs.py - an ARC RANGE view on the Turret Layout window.

The Turret Layout draws each mount's firing arc as a small fan of one fixed size, lit one at a time under the cursor. This mod puts
a two-part switch, LAYOUT | ARC RANGE, in the corner of the layout's ship canvas. ARC RANGE replaces the canvas and the lists beside
it with a top-down view drawn TO SCALE: every loaded turret's arc at the reach the server reports for it (controllers and plugins
included), over rings of round distances, so you can see where the arcs overlap and where the ship has no cover at all.

  * the mouse wheel zooms (FIT puts it back); the cursor reads out the bearing and distance under it and which turrets reach it
    and how much damage they add up to;
  * the list on the right names every turret with its reach; hover one to light its arc, click one to hide or show it
    (SHOW ALL brings them back);
  * mounts with no weapon have nothing to draw and are only counted.

Everything is display: nothing is read or sent beyond the turret state the client already has, and LAYOUT is the game's own screen
untouched (drag and drop, controllers and Remove All work there as before). The hooks are total: an error switches the view off for
the session and the game's layout carries on. Off with STAR_EMPIRE_NO_TURRET_ARCS=1.

How it hooks in: ``install`` runs a function after the game's ``_draw_turret_layout`` (by name, no anchor in the game's text), which
paints over the layout's canvas and sidebar when ARC RANGE is up and draws the switch; the clicks on the switch and the view's own
controls are taken from the frame's events before the game sees them (``filter_events``, one line in Client.py).
"""

from __future__ import annotations

import logging
import math
import os
import sys

import pygame

import turret_arcs_model as model

logger = logging.getLogger(__name__)

ENV_OFF = "STAR_EMPIRE_NO_TURRET_ARCS"
VIEW_LAYOUT, VIEW_ARCS = "layout", "arcs"
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.3, 40.0, 1.2

# One colour per mount number, so a mount keeps its colour while the fit changes. Far apart in hue.
MOUNT_COLOURS = ((95, 170, 255), (255, 170, 60), (100, 230, 180), (255, 100, 120), (190, 130, 255), (240, 220, 90),
                 (80, 220, 230), (255, 140, 200), (150, 230, 90), (255, 120, 60), (130, 160, 255), (210, 210, 210),
                 (90, 200, 140), (255, 190, 150), (170, 110, 255), (120, 230, 255))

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


def colour_of(index: int) -> tuple:
    return MOUNT_COLOURS[int(index) % len(MOUNT_COLOURS)]


# ── state ────────────────────────────────────────────────────────────────────

def _state(win) -> dict:
    state = win.__dict__.get("_ta")
    if state is None:
        state = {"view": VIEW_LAYOUT, "zoom": 1.0, "hidden": set(), "scroll": 0, "armed": None,
                 "rects": {}, "rows": [], "canvas": None, "list": None, "text": {}, "ship": (None, None)}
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
    panel = getattr(win, "_turret_layout_panel_rect", None)
    header = getattr(win, "_turret_layout_header_rect", None)
    hardpoints = list(getattr(win, "_turret_state", {}).get("hardpoints", []) or [])
    if not getattr(win, "_turret_layout_open", False) or panel is None or header is None or not hardpoints:
        return
    screen = ctx.screen
    canvas, sidebar = layout_rects(win, panel, header)
    if state["view"] == VIEW_ARCS:
        _release_game_controls(win)
        _draw_arcs(win, state, screen, canvas, sidebar, hardpoints, mouse)
    _draw_switch(win, state, screen, canvas, mouse)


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


def _arcs_layer(state: dict, canvas: pygame.Rect, centre, scale: float, visible: list, lifted):
    """The arcs of every shown turret on one transparent layer the size of the canvas, each one blended over the others (a
    drawing call writes alpha instead of blending it, so every arc is drawn on its own scratch layer first). Kept until the
    scale, the shown turrets, the lit one or the turrets themselves change: the cursor moving over the canvas costs a blit."""
    key = (canvas.size, round(scale, 9), tuple(visible), lifted)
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
        _draw_wedge(scratch, mount, canvas.topleft, centre, scale, colour_of(mount.index), fill, edge, width)
        layer.blit(scratch, (0, 0))
    state["layer_key"], state["layer"] = key, layer
    return layer


def _draw_arcs(win, state, screen, canvas, sidebar, hardpoints, mouse) -> None:
    s, c = win._s, _colours
    mounts, skipped = model.mounts_from(hardpoints)
    by_index = {mount.index: mount for mount in mounts}
    hidden = state["hidden"]
    visible = [mount for mount in mounts if mount.index not in hidden]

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

    screen.blit(_arcs_layer(state, canvas, centre, scale, visible, lifted), canvas.topleft)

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
        pygame.draw.circle(screen, colour_of(mount.index), (round(mx), round(my)), 2)
    placed: list = []
    for mount in visible:
        lx, ly = model.label_point(mount, centre, scale, inset=s(9))
        if not canvas.collidepoint(lx, ly):
            continue
        label = _text(win, state, str(mount.index), 11, colour_of(mount.index))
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

    over = canvas.collidepoint(mouse)
    readout = None
    if over:
        forward, right = model.to_world(mouse[0], mouse[1], centre, scale)
        bearing, distance = model.bearing_and_distance(forward, right)
        hits = model.covering(visible, forward, right)
        pygame.draw.circle(screen, c["value"], mouse, s(3), 1)
        names = "  ".join(f"#{mount.index}" for mount in hits)
        if hits:
            total = sum(mount.dps for mount in hits)
            readout = (f"{bearing:.0f} deg  {model.units(distance)} out", f"{len(hits)} in range: {names}   {model.dps_text(total)} dps")
        else:
            readout = (f"{bearing:.0f} deg  {model.units(distance)} out", "no turret reaches here")
    screen.set_clip(previous)

    screen.blit(_text(win, state, "TURRET ARC RANGE  (TO SCALE)", 11, c["caption"]), (canvas.x + s(8), canvas.y + s(7)))
    fore = _text(win, state, "FORE", 10, c["caption"], bold=False)
    screen.blit(fore, (canvas.centerx - fore.get_width() // 2, canvas.y + s(4)))
    note = _text(win, state, f"rings every {model.short_units(step)}  -  wheel zooms", 10, c["caption"], bold=False)
    screen.blit(note, (canvas.x + s(8), canvas.y + s(22)))
    if not mounts:
        empty = _text(win, state, "No turret has a weapon fitted.", 13, c["caption"])
        screen.blit(empty, (canvas.centerx - empty.get_width() // 2, canvas.centery + s(40)))
    if readout:
        top = _text(win, state, readout[0], 12, c["value"])
        second = _fit_text(win, state, readout[1], 12, canvas.w - s(16))
        bottom = _text(win, state, second, 12, c["ok"] if "in range" in readout[1] else c["energy"])
        y = canvas.bottom - top.get_height() - bottom.get_height() - s(10)
        screen.blit(top, (canvas.x + s(8), y))
        screen.blit(bottom, (canvas.x + s(8), y + top.get_height() + 1))

    _draw_legend(win, state, screen, sidebar, mounts, by_index, skipped, hidden, lifted, mouse)


def _draw_legend(win, state, screen, sidebar, mounts, by_index, skipped, hidden, lifted, mouse) -> None:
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
        colour = colour_of(mount.index)
        box = pygame.Rect(row.x + s(8), row.y + (row_h - s(12)) // 2, s(12), s(12))
        if shown:
            pygame.draw.rect(screen, colour, box)
        else:
            pygame.draw.rect(screen, colour, box, 1)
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
                 ("click it to hide or show it", c["caption"], False)]
    line_y = box.y + s(2)
    for text, colour, bold in lines:
        fitted = _fit_text(win, state, text, 12, box.w, bold)
        surface = _text(win, state, fitted, 12, colour, bold)
        screen.blit(surface, (box.x, line_y))
        line_y += surface.get_height() + 1


# ── the clicks ───────────────────────────────────────────────────────────────

def _target_at(state: dict, pos) -> "tuple | None":
    """What a press at *pos* lands on: ``("switch", "layout" | "arcs" | "fit" | "all")`` or ``("row", mount index)``."""
    for name in ("layout", "arcs", "fit", "all"):
        rect = state["rects"].get(name)
        if rect is not None and rect.collidepoint(pos):
            return ("switch", name)
    if state["view"] == VIEW_ARCS:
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
    elif kind == "row":
        state["hidden"] ^= {what}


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

def install(render_mixin_cls) -> list:
    """Hook the game's ``_draw_turret_layout`` (a function runs after it). Idempotent; never raises."""
    global _colours
    if render_mixin_cls.__dict__.get("_turret_arcs_installed"):
        return []
    import modloader
    _colours = _palette(sys.modules.get(render_mixin_cls.__module__))
    problems = modloader.install_methods(render_mixin_cls, None, None, (),
                                         after={"_draw_turret_layout": after_draw_turret_layout})
    render_mixin_cls._turret_arcs_installed = True
    return problems


# what test_mods_apply checks after every game update: (game module, game class, game method, the function that runs around it)
HOOKS = (("render_mixin", "RenderMixin", "_draw_turret_layout", "after_draw_turret_layout"),)
