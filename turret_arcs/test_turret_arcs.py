"""The ARC RANGE view on the real Turret Layout panel (software surface): the switch, the view, the clicks, the hooks."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pygame

import turret_arcs as ta
import turret_arcs_model as model
from test_turret_arcs_model import CAIRNLORD
from render_mixin import RenderMixin
from test_turret_layout_point_defense import LayoutOwner

SIZE = (1280, 800)


class Owner(LayoutOwner):
    def __init__(self):
        super().__init__()
        self._turret_state = {"turrets_enabled": True, "hardpoints": [dict(row, upgrade_slots=2, upgrades=[])
                                                                      for row in CAIRNLORD]}

    def _find_my_entity(self):
        return {"ship_type": "test_hull", "radius": 420}


def press(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=pos)


def release(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, button=button, pos=pos)


class ArcViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        ta.install(RenderMixin)          # what Client.py's last lines do: the game's own draw now calls ours

    def setUp(self):
        ta.reset_for_tests()
        self.owner = Owner()
        self.screen = pygame.Surface(SIZE)
        self.ctx = SimpleNamespace(screen=self.screen, win_w=SIZE[0], win_h=SIZE[1])
        self.state = ta._state(self.owner)

    def draw(self, mouse=(0, 0)):
        with patch("pygame.mouse.get_pos", return_value=mouse):
            self.owner._draw_turret_layout(self.ctx)

    def click(self, rect):
        """A full click on the centre of *rect* through the frame's event filter; the events that reach the game."""
        return ta.filter_events(self.owner, [press(rect.center), release(rect.center)])

    def go_arcs(self):
        self.draw()
        self.assertEqual(self.click(self.state["rects"]["arcs"]), [])
        self.draw()
        self.assertEqual(self.state["view"], ta.VIEW_ARCS)

    # --- where the game's own canvas is ---

    def test_the_canvas_is_where_the_game_draws_it(self):
        canvas_fills = []
        real = pygame.draw.rect

        def spy(surface, colour, rect, *args, **kwargs):
            if tuple(colour) == tuple(ta._colours["canvas"]) and isinstance(rect, pygame.Rect):
                canvas_fills.append(pygame.Rect(rect))
            return real(surface, colour, rect, *args, **kwargs)

        with patch("pygame.draw.rect", side_effect=spy):
            self.draw()
        canvas, sidebar = ta.layout_rects(self.owner, self.owner._turret_layout_panel_rect,
                                          self.owner._turret_layout_header_rect)
        self.assertIn(canvas, canvas_fills)
        self.assertLess(canvas.right, sidebar.x)
        self.assertEqual((canvas.y, canvas.h), (sidebar.y, sidebar.h))
        self.assertTrue(self.owner._turret_layout_panel_rect.contains(canvas.union(sidebar)))

    # --- the switch ---

    def test_the_switch_sits_in_the_canvas_corner_and_leaves_the_layout_alone(self):
        self.draw()
        canvas, _ = ta.layout_rects(self.owner, self.owner._turret_layout_panel_rect,
                                    self.owner._turret_layout_header_rect)
        rects = self.state["rects"]
        self.assertEqual(set(rects), {"layout", "arcs"})
        self.assertTrue(canvas.contains(rects["layout"]) and canvas.contains(rects["arcs"]))
        self.assertFalse(rects["layout"].colliderect(rects["arcs"].inflate(-2, 0)))
        self.assertEqual(self.state["view"], ta.VIEW_LAYOUT)
        self.assertTrue(self.owner._turret_layout_hp_rects)          # the game's own drop targets are still there

    def test_a_click_on_arc_range_switches_and_the_game_never_sees_it(self):
        self.draw()
        other = pygame.event.Event(pygame.MOUSEMOTION, pos=(5, 5), rel=(0, 0), buttons=(0, 0, 0))
        kept = ta.filter_events(self.owner, [press(self.state["rects"]["arcs"].center), other,
                                             release(self.state["rects"]["arcs"].center)])
        self.assertEqual(kept, [other])
        self.assertEqual(self.state["view"], ta.VIEW_ARCS)

    def test_a_press_that_slides_off_the_button_does_nothing(self):
        self.draw()
        rect = self.state["rects"]["arcs"]
        self.assertEqual(ta.filter_events(self.owner, [press(rect.center), release((3, 3))]), [])
        self.assertEqual(self.state["view"], ta.VIEW_LAYOUT)

    def test_other_clicks_reach_the_game(self):
        self.draw()
        events = [press((5, 5)), release((5, 5)), press((5, 5), button=3)]
        self.assertEqual(ta.filter_events(self.owner, events), events)

    def test_the_switch_goes_back_to_the_layout(self):
        self.go_arcs()
        self.click(self.state["rects"]["layout"])
        self.draw()
        self.assertEqual(self.state["view"], ta.VIEW_LAYOUT)
        self.assertTrue(self.owner._turret_layout_hp_rects)

    def test_nothing_is_taken_while_the_layout_is_closed(self):
        self.draw()
        rect = self.state["rects"]["arcs"]
        self.owner._turret_layout_open = False
        events = [press(rect.center), release(rect.center)]
        self.assertEqual(ta.filter_events(self.owner, events), events)
        self.assertEqual(self.state["view"], ta.VIEW_LAYOUT)

    # --- the view ---

    def test_the_view_covers_the_layout_and_nothing_under_it_can_be_hit(self):
        self.go_arcs()
        self.assertEqual(self.owner._turret_layout_hp_rects, {})
        self.assertEqual(self.owner._turret_layout_item_rects, [])
        self.assertEqual(self.owner._turret_layout_turret_row_rects, [])
        self.assertIsNone(self.owner._turret_layout_turrets_toggle_rect)
        self.assertIsNotNone(self.owner._turret_layout_close_rect)        # the header keeps its own buttons

    def test_a_carried_item_or_menu_is_dropped_on_the_way_in(self):
        self.draw()
        self.owner._turret_layout_drag_item = {"kind": "weapon"}
        self.owner._turret_layout_context = {"hardpoint_index": 2, "x": 1, "y": 1}
        self.click(self.state["rects"]["arcs"])
        self.assertIsNone(self.owner._turret_layout_drag_item)
        self.assertIsNone(self.owner._turret_layout_context)

    def pixel(self, forward, right, scale=None):
        canvas = self.state["canvas"]
        centre = (canvas.centerx, canvas.centery)
        scale = scale or model.fit_scale(model.mounts_from(self.owner._turret_state["hardpoints"])[0],
                                         canvas.w, canvas.h) * self.state["zoom"]
        x, y = model.to_screen(forward, right, centre, scale)
        return tuple(self.screen.get_at((round(x), round(y))))[:3]

    def test_arcs_are_drawn_to_their_real_reach(self):
        self.go_arcs()
        background = tuple(ta._colours["canvas"])
        inside = self.pixel(7000, 40)                      # ahead, inside the front pair's and the all-round arcs
        self.assertNotEqual(inside, background)
        self.assertGreater(sum(inside), sum(background) + 20)
        beyond = self.pixel(10800, -3000)                  # past the longest edge (10,447 from a mount 150 out), off the rings
        self.assertLess(sum(beyond), sum(background) + 25)
        behind_front_guns = self.pixel(-7000, 3000)        # inside only the all-round mount's circle (9,280 from 157 ahead)
        self.assertNotEqual(behind_front_guns, background)

    def test_a_hidden_turret_disappears_and_comes_back(self):
        self.go_arcs()
        self.draw()
        self.assertEqual(len(self.state["last_rows"]), 13)
        before = self.pixel(1500, 10000)                   # reached only by the right-hand flank siege cannons (4 and 6)
        self.assertNotEqual(before, tuple(ta._colours["canvas"]))
        for index in (4, 5, 6, 7):
            row = dict(self.state["rows"])[index]
            self.click(row)
            self.draw()
        self.assertEqual(self.state["hidden"], {4, 5, 6, 7})
        self.assertIn("all", self.state["rects"])
        self.assertLessEqual(sum(self.pixel(1500, 10000)), sum(tuple(ta._colours["canvas"])) + 25)
        self.click(self.state["rects"]["all"])
        self.draw()
        self.assertEqual(self.state["hidden"], set())
        self.assertEqual(self.pixel(1500, 10000), before)

    def test_hovering_a_row_lights_that_arc_and_dims_the_rest(self):
        self.go_arcs()
        self.draw()
        plain = self.pixel(7000, 40)
        row = dict(self.state["rows"])[12]
        self.draw(mouse=row.center)
        self.draw(mouse=row.center)
        lit = self.pixel(7000, 40)
        self.assertNotEqual(lit, plain)

    def test_the_wheel_zooms_over_the_canvas_and_fit_puts_it_back(self):
        self.go_arcs()
        canvas = self.state["canvas"]
        with patch("pygame.mouse.get_pos", return_value=canvas.center):
            kept = ta.filter_events(self.owner, [pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=2)])
        self.assertEqual(kept, [])
        self.assertAlmostEqual(self.state["zoom"], ta.ZOOM_STEP ** 2)
        self.draw()
        self.click(self.state["rects"]["fit"])
        self.assertEqual(self.state["zoom"], 1.0)
        with patch("pygame.mouse.get_pos", return_value=canvas.center):
            ta.filter_events(self.owner, [pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-50)])
        self.assertEqual(self.state["zoom"], ta.ZOOM_MIN)
        with patch("pygame.mouse.get_pos", return_value=canvas.center):
            ta.filter_events(self.owner, [pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=50)])
        self.assertEqual(self.state["zoom"], ta.ZOOM_MAX)

    def test_the_wheel_in_the_layout_view_is_left_to_the_game(self):
        self.draw()
        event = pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1)
        self.assertEqual(ta.filter_events(self.owner, [event]), [event])

    def test_the_list_scrolls_when_it_is_longer_than_its_box(self):
        self.go_arcs()
        small = pygame.Surface((900, 560))
        self.ctx = SimpleNamespace(screen=small, win_w=900, win_h=560)
        self.draw()
        listing = self.state["list"]
        self.assertLess(listing.h, 13 * self.owner._s(22))
        with patch("pygame.mouse.get_pos", return_value=listing.center):
            self.assertEqual(ta.filter_events(self.owner, [pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-3)]), [])
        self.assertGreater(self.state["scroll"], 0)
        self.draw()
        self.assertTrue(all(listing.contains(rect) for _, rect in self.state["rows"]))

    def test_a_mount_with_no_weapon_is_counted_and_a_bare_ship_says_so(self):
        for row in self.owner._turret_state["hardpoints"]:
            row["weapon_type"] = None
        self.go_arcs()
        self.draw(mouse=self.state["canvas"].center)                  # nothing to draw, nothing to reach: still draws
        self.assertEqual(self.state["rows"], [])

    # --- colours and the picker ---

    def open_picker(self, index):
        self.go_arcs()
        self.draw()
        swatch = dict(self.state["swatches"])[index]
        self.click(swatch)
        self.draw()
        return swatch

    def test_every_turret_has_a_colour_square_apart_from_the_hide_click(self):
        self.go_arcs()
        self.draw()
        swatches = dict(self.state["swatches"])
        self.assertEqual(sorted(swatches), list(range(13)))
        row = dict(self.state["rows"])[4]
        self.assertTrue(row.contains(swatches[4]))
        self.assertEqual(self.state["hidden"], set())
        self.click(swatches[4])
        self.draw()
        self.assertEqual(self.state["hidden"], set())                          # the square opens the picker; it hides nothing
        self.assertEqual(self.state["picker"], 4)

    def test_the_picker_offers_the_colours_and_default_beside_the_list(self):
        self.open_picker(4)
        cells = self.state["picker_cells"]
        self.assertEqual(len(cells), len(ta.cfg.PICKER_COLOURS) + 1)
        self.assertIsNone(cells[-1][1])
        _, sidebar = ta.layout_rects(self.owner, self.owner._turret_layout_panel_rect, self.owner._turret_layout_header_rect)
        self.assertLessEqual(self.state["picker_rect"].right, sidebar.x)
        self.assertTrue(all(self.state["picker_rect"].contains(rect) for rect, _ in cells))

    def test_picking_a_colour_recolours_the_arc_and_saves_it_for_this_ship(self):
        self.open_picker(4)
        before = self.pixel(1500, 10000)                                       # reached only by the flank cannons 4 and 6
        red = (255, 70, 70)
        cell = next(rect for rect, colour in self.state["picker_cells"] if colour == red)
        kept = self.click(cell)
        self.assertEqual(kept, [])
        self.draw()
        self.assertIsNone(self.state["picker"])
        self.assertEqual(ta.colour_of(self.owner, 4), red)
        self.assertNotEqual(ta.colour_of(self.owner, 6), red)
        self.assertNotEqual(self.pixel(1500, 10000), before)
        with open(ta.cfg.path(), encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["colours"], {"test_hull": {"4": [255, 70, 70]}})

    def test_default_puts_the_palette_colour_back(self):
        ta.set_colour(self.owner, 4, (255, 70, 70))
        self.open_picker(4)
        self.click(self.state["picker_cells"][-1][0])
        self.assertEqual(ta.colour_of(self.owner, 4), ta.cfg.MOUNT_COLOURS[4])
        self.assertEqual(ta.cfg.settings["colours"], {})

    def test_a_press_elsewhere_closes_the_picker_and_the_same_square_toggles_it(self):
        swatch = self.open_picker(4)
        self.click(swatch)
        self.assertIsNone(self.state["picker"])
        self.click(swatch)
        self.draw()
        self.assertEqual(self.state["picker"], 4)
        self.click(dict(self.state["swatches"])[5])                           # another square: the picker moves to it
        self.draw()
        self.assertEqual(self.state["picker"], 5)
        ta.filter_events(self.owner, [press((3, 3)), release((3, 3))])
        self.assertIsNone(self.state["picker"])

    def test_a_press_on_the_pickers_own_background_does_nothing(self):
        self.open_picker(4)
        box = self.state["picker_rect"]
        free = next((x, y) for x in range(box.x + 2, box.right - 2) for y in range(box.y + 2, box.y + 8)
                    if not any(rect.collidepoint((x, y)) for rect, _ in self.state["picker_cells"]))
        self.assertEqual(ta.filter_events(self.owner, [press(free), release(free)]), [])
        self.assertEqual(self.state["picker"], 4)

    def test_the_picker_goes_with_the_view_and_with_the_layout(self):
        self.open_picker(4)
        self.click(self.state["rects"]["layout"])
        self.draw()
        self.assertIsNone(self.state["picker"])
        self.open_picker(4)
        self.owner._turret_layout_open = False
        self.draw()
        self.assertIsNone(self.state["picker"])

    def test_colours_are_per_ship(self):
        ta.set_colour(self.owner, 4, (255, 70, 70))
        other = Owner()
        other._find_my_entity = lambda: {"ship_type": "another_hull", "radius": 100}
        self.assertEqual(ta.colour_of(other, 4), ta.cfg.MOUNT_COLOURS[4])
        self.assertEqual(ta.colour_of(self.owner, 4), (255, 70, 70))

    # --- the tooltip ---

    def test_the_cursor_gets_a_tooltip_with_the_damage_of_the_turrets_that_reach_it(self):
        self.go_arcs()
        self.draw(mouse=(5, 5))
        self.assertIsNone(self.state["tip_rect"])                              # off the canvas: none
        canvas = self.state["canvas"]
        centre = (canvas.centerx, canvas.centery)
        scale = model.fit_scale(model.mounts_from(self.owner._turret_state["hardpoints"])[0], canvas.w, canvas.h)
        x, y = model.to_screen(1500, 10000, centre, scale)                     # only the right-hand flank cannons reach this
        self.draw(mouse=(round(x), round(y)))
        tip = self.state["tip_rect"]
        self.assertIsNotNone(tip)
        self.assertTrue(canvas.contains(tip))
        mounts, _ = model.mounts_from(self.owner._turret_state["hardpoints"])
        self.assertEqual({m.index for m in model.covering(mounts, *model.to_world(round(x), round(y), centre, scale))}, {4, 6})

    def test_the_tooltip_sits_inside_the_canvas_even_in_its_corners(self):
        self.go_arcs()
        canvas = self.state["canvas"]
        for corner in (canvas.topleft, canvas.topright, canvas.bottomleft, canvas.bottomright):
            near = (min(max(corner[0], canvas.x + 3), canvas.right - 4), min(max(corner[1], canvas.y + 40), canvas.bottom - 40))
            self.draw(mouse=near)
            tip = self.state["tip_rect"]
            if tip is not None:
                self.assertTrue(canvas.contains(tip), (near, tip))

    def test_no_tooltip_over_the_buttons_or_the_picker(self):
        self.go_arcs()
        self.draw(mouse=self.state["rects"]["fit"].center)
        self.assertIsNone(self.state["tip_rect"])
        self.open_picker(4)
        self.draw(mouse=self.state["picker_rect"].center)
        self.assertIsNone(self.state["tip_rect"])

    def test_the_flight_tip_switch_flips_and_is_saved(self):
        self.go_arcs()
        self.draw()
        self.assertTrue(ta.cfg.settings["flight_tooltip"])
        self.click(self.state["rects"]["tip"])
        self.assertFalse(ta.cfg.settings["flight_tooltip"])
        with open(ta.cfg.path(), encoding="utf-8") as handle:
            self.assertFalse(json.load(handle)["flight_tooltip"])
        self.draw()
        self.click(self.state["rects"]["tip"])
        self.assertTrue(ta.cfg.settings["flight_tooltip"])

    # --- trouble ---

    def test_an_error_switches_the_view_off_for_the_session_and_the_game_carries_on(self):
        with patch.object(ta, "draw", side_effect=RuntimeError("boom")):
            with self.assertLogs(ta.logger, "ERROR"):
                ta.after_draw_turret_layout(self.owner, self.ctx)
        self.assertFalse(ta.enabled())
        self.assertEqual(ta.filter_events(self.owner, [press((1, 1))])[0].pos, (1, 1))
        ta.after_draw_turret_layout(self.owner, self.ctx)             # does nothing now

    def test_the_environment_switch_turns_it_off(self):
        with patch.dict(os.environ, {ta.ENV_OFF: "1"}):
            self.assertFalse(ta.enabled())
            self.owner._draw_turret_layout(self.ctx)
            ta.after_draw_turret_layout(self.owner, self.ctx)
            self.assertEqual(self.state["rects"], {})

    def test_the_hook_is_on_the_games_method_and_nothing_else_is_missing(self):
        import modloader
        self.assertEqual(modloader.attachment_problems(ta), [])

    def test_a_layout_that_closed_itself_leaves_nothing_behind(self):
        self.go_arcs()
        self.owner._turret_layout_open = False
        self.draw()
        self.assertEqual(self.state["rects"], {})

    def test_a_ship_with_no_mounts_at_all_draws_nothing(self):
        self.owner._turret_state = {"turrets_enabled": True, "hardpoints": []}
        self.draw()
        self.assertEqual(self.state["rects"], {})


class FlightTests(unittest.TestCase):
    """The arcs in the flight view (ARC OVERLAY [P]), on a stand-in world: the ship at (50000, 40000), 0.03 pixels per unit."""
    K = 0.03

    @classmethod
    def setUpClass(cls):
        pygame.init()

    def setUp(self):
        ta.reset_for_tests()
        self.win = Owner()
        self.win._show_turret_overlay = True
        self.win._station_overlay = None
        self.win._local_x, self.win._local_y, self.win._local_angle = 50000.0, 40000.0, 0.0
        self.screen = pygame.Surface((1280, 800))
        self.screen.fill((3, 5, 9))
        k = self.K
        self.ctx = SimpleNamespace(screen=self.screen, win_w=1280, win_h=800,
                                   w2s=lambda x, y: (640 + (x - 50000.0) * k, 400 + (y - 40000.0) * k))

    def draw(self):
        ta.draw_world(self.win, self.ctx)

    def painted(self, x, y, *colours):
        """Is one of *colours* within a pixel of (x, y)? (Mirrored or neighbouring turrets of one reach draw the same arc to
        within a pixel, and the later one is on top: so a test names every turret that could be.)"""
        wanted = {tuple(colour) for colour in colours}
        return any(tuple(self.screen.get_at((round(x) + dx, round(y) + dy)))[:3] in wanted
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1))

    def test_a_flank_cannons_arc_ends_at_its_real_range_dead_to_the_side(self):
        self.draw()
        # Mount 4: 86.2 forward, 149.1 right, facing 90 (due right), reach 10,447.
        x = 640 + 149.1 * self.K + 10447.2 * self.K
        y = 400 - 86.2 * self.K
        flank = [ta.world_colour(self.win, index) for index in (4, 6)]
        self.assertTrue(self.painted(x, y, *flank))
        self.assertFalse(self.painted(x + 12, y, *flank))                      # and not a pixel beyond the arc

    def test_the_arcs_turn_with_the_ship(self):
        self.win._local_angle = 90.0                                          # nose to the right: that mount now faces down
        self.draw()
        # Mount 4 sits 86.2 ahead (screen right) and 149.1 to starboard (screen down); its 90 deg facing is now 180: down.
        x = 640 + 86.2 * self.K
        y = 400 + 149.1 * self.K + 10447.2 * self.K
        self.assertTrue(self.painted(x, y, ta.world_colour(self.win, 4), ta.world_colour(self.win, 6)))

    def test_a_front_gun_reaches_up_the_screen(self):
        self.draw()
        self.assertTrue(self.painted(640 + 76.2 * self.K, 400 - 293.9 * self.K - 8296.3 * self.K,
                                     ta.world_colour(self.win, 2), ta.world_colour(self.win, 3)))

    def test_every_turret_is_drawn_in_its_own_colour_and_the_all_round_turret_as_a_ring(self):
        self.draw()
        self.assertTrue(self.painted(640, 400 - 405.4 * self.K - 1500 * self.K, ta.world_colour(self.win, 0)))     # mount 0's ring, top
        self.assertTrue(self.painted(640, 400 - 156.9 * self.K - 9280.3 * self.K, ta.world_colour(self.win, 12)))  # mount 12's ring, top
        self.assertNotEqual(ta.world_colour(self.win, 0), ta.world_colour(self.win, 12))

    def test_a_picked_colour_is_what_the_flight_arc_is_drawn_in(self):
        ta.set_colour(self.win, 12, (255, 0, 0))                                # the one turret with a reach of its own
        self.assertEqual(ta.world_colour(self.win, 12), (204, 0, 0))
        self.draw()
        self.assertTrue(self.painted(640, 400 - 156.9 * self.K - 9280.3 * self.K, (204, 0, 0)))

    def test_turrets_switched_off_grey_the_arcs(self):
        self.win._turret_state["turrets_enabled"] = False
        self.draw()
        self.assertTrue(self.painted(640 + 76.2 * self.K, 400 - 293.9 * self.K - 8296.3 * self.K, ta.WORLD_COLOUR_OFF))
        self.assertFalse(self.painted(640 + 76.2 * self.K, 400 - 293.9 * self.K - 8296.3 * self.K,
                                      ta.world_colour(self.win, 2)))

    def test_one_label_per_reach_with_how_many_turrets_share_it(self):
        self.draw()
        labels = {key[0] for key in self.win.__dict__["_ta_world_labels"]}
        self.assertEqual(labels, {"10,447 x4", "9,455 x4", "8,296 x2", "9,280", "1,500 x2"})

    def test_labels_never_overlap_and_stay_on_screen(self):
        for k in (0.012, 0.02, 0.03, 0.05):
            self.K = k
            self.ctx.w2s = lambda x, y, k=k: (640 + (x - 50000.0) * k, 400 + (y - 40000.0) * k)
            self.screen.fill((3, 5, 9))
            boxes = ta.draw_world(self.win, self.ctx)
            for position, box in enumerate(boxes):
                self.assertTrue(self.screen.get_rect().contains(box), (k, box))
                self.assertEqual(box.collidelist(boxes[position + 1:]), -1, (k, box))

    def test_when_the_arcs_are_off_screen_the_reach_is_written_at_the_screen_edge_with_a_pointer(self):
        self.K = 0.1                                                          # 10,447 units are 1,045 px: past the screen
        self.ctx.w2s = lambda x, y: (640 + (x - 50000.0) * 0.1, 400 + (y - 40000.0) * 0.1)
        boxes = ta.draw_world(self.win, self.ctx)
        written = {key[0] for key in self.win.__dict__["_ta_world_labels"]}
        self.assertIn("10,447 x4 >", written)
        self.assertIn("8,296 x2 >", written)
        self.assertGreaterEqual(len(boxes), 3)
        for box in boxes:
            self.assertTrue(self.screen.get_rect().contains(box))

    def test_how_far_a_ray_stays_inside_a_box(self):
        self.assertEqual(ta._ray_inside((100, 100), 1.0, 0.0, 0, 0, 500, 400, 1e9), 400.0)
        self.assertEqual(ta._ray_inside((100, 100), 0.0, -1.0, 0, 20, 500, 400, 1e9), 80.0)
        self.assertEqual(ta._ray_inside((100, 100), 1.0, 0.0, 0, 0, 500, 400, 50.0), 50.0)
        self.assertEqual(ta._ray_inside((600, 100), 1.0, 0.0, 0, 0, 500, 400, 1e9), 0.0)

    def test_nothing_is_drawn_when_the_overlay_is_off_or_docked_or_the_ship_is_unknown(self):
        blank = pygame.image.tobytes(self.screen, "RGB")
        self.win._show_turret_overlay = False
        self.draw()
        self.assertEqual(pygame.image.tobytes(self.screen, "RGB"), blank)
        self.win._show_turret_overlay = True
        self.win._station_overlay = object()
        self.draw()
        self.assertEqual(pygame.image.tobytes(self.screen, "RGB"), blank)
        self.win._station_overlay = None
        self.win._find_my_entity = lambda: None
        self.draw()
        self.assertEqual(pygame.image.tobytes(self.screen, "RGB"), blank)
        self.assertNotEqual(self.win._turret_state["hardpoints"], [])

    def test_empty_mounts_draw_nothing(self):
        for row in self.win._turret_state["hardpoints"]:
            row["weapon_type"] = None
        blank = pygame.image.tobytes(self.screen, "RGB")
        self.draw()
        self.assertEqual(pygame.image.tobytes(self.screen, "RGB"), blank)

    def test_a_huge_zoom_still_draws_quickly(self):
        import time
        self.K = 3.0
        k = self.K
        self.ctx.w2s = lambda x, y: (640 + (x - 50000.0) * k, 400 + (y - 40000.0) * k)
        started = time.monotonic()
        for _ in range(5):
            self.draw()
        self.assertLess(time.monotonic() - started, 1.5)

    # --- the tooltip in flight ---

    def tip_at(self, mouse):
        with patch("pygame.mouse.get_pos", return_value=mouse):
            self.draw()
        return dict(ta._state(self.win))                                        # a copy: the next frame rewrites the original

    def test_the_cursor_over_the_flank_gets_the_damage_of_the_turrets_that_reach_it(self):
        # A point 6,000 units dead to the right of the ship: the four flank cannons and thumpers reach it, and the all-round cannon.
        state = self.tip_at((640 + 6000 * self.K, 400))
        self.assertIsNotNone(state["tip_rect"])
        self.assertEqual(set(state["tip_rows"]), {4, 5, 6, 7, 8, 9, 10, 11, 12} & set(state["tip_rows"]))
        self.assertIn(4, state["tip_rows"])
        self.assertNotIn(0, state["tip_rows"])                                  # point defence is too short
        self.assertTrue(self.screen.get_rect().contains(state["tip_rect"]))

    def test_the_tooltip_follows_the_ships_heading(self):
        self.win._local_angle = 180.0                                           # tail to the top: that flank is now on the left
        right_side = self.tip_at((640 + 6000 * self.K, 400))
        left_side = self.tip_at((640 - 6000 * self.K, 400))
        self.assertIn(4, left_side["tip_rows"])                                 # 4 faces starboard: the left of a ship turned about
        self.assertNotIn(5, left_side["tip_rows"])
        self.assertIn(5, right_side["tip_rows"])
        self.assertNotIn(4, right_side["tip_rows"])

    def test_no_tooltip_where_no_turret_reaches(self):
        self.assertIsNone(self.tip_at((640 + 30000 * self.K, 400 - 30000 * self.K))["tip_rect"])
        self.assertIsNone(self.tip_at((20, 20))["tip_rect"])

    def test_no_tooltip_over_a_panel_or_the_map_or_with_the_switch_off(self):
        point = (640 + 6000 * self.K, 400)
        self.win._gui_windows = SimpleNamespace(route_pointer=lambda pos: SimpleNamespace(blocked=True))
        self.assertIsNone(self.tip_at(point)["tip_rect"])
        self.win._gui_windows = SimpleNamespace(route_pointer=lambda pos: SimpleNamespace(blocked=False))
        self.assertIsNotNone(self.tip_at(point)["tip_rect"])
        self.win._galaxy_map_open = True
        self.assertIsNone(self.tip_at(point)["tip_rect"])
        self.win._galaxy_map_open = False
        ta.cfg.update({**ta.cfg.settings, "flight_tooltip": False})
        self.assertIsNone(self.tip_at(point)["tip_rect"])

    def test_a_broken_window_manager_does_not_stop_the_tooltip(self):
        def broken(pos):
            raise RuntimeError("no manager")
        self.win._gui_windows = SimpleNamespace(route_pointer=broken)
        self.assertIsNotNone(self.tip_at((640 + 6000 * self.K, 400))["tip_rect"])

    def test_with_the_turrets_switched_off_the_tooltip_says_so(self):
        self.win._turret_state["turrets_enabled"] = False
        self.assertIsNotNone(self.tip_at((640 + 6000 * self.K, 400))["tip_rect"])
        self.assertTrue(any("turrets off" in key[0] for key in self.win._ta["text"]))

    def test_nothing_is_drawn_for_the_tooltip_when_the_overlay_is_off(self):
        self.win._show_turret_overlay = False
        self.assertIsNone(self.tip_at((640 + 6000 * self.K, 400))["tip_rect"])

    # --- the hook, next to another wrapper on the same method (range_rings wraps it too) ---

    def make_window_class(self):
        calls = []

        class Window:
            def _draw_turret_aim_overlay(self, ctx):
                calls.append("game")
                return "result"
        return Window, calls

    def test_the_hook_runs_after_the_games_overlay_and_keeps_its_result(self):
        Window, calls = self.make_window_class()
        ta.install(RenderMixin, Window)
        with patch.object(ta, "draw_world", side_effect=lambda win, ctx: calls.append("arcs")):
            self.assertEqual(Window()._draw_turret_aim_overlay(self.ctx), "result")
        self.assertEqual(calls, ["game", "arcs"])
        self.assertEqual(ta.install(RenderMixin, Window), [])                  # idempotent
        with patch.object(ta, "draw_world", side_effect=lambda win, ctx: calls.append("arcs")):
            Window()._draw_turret_aim_overlay(self.ctx)
        self.assertEqual(calls.count("arcs"), 2)

    def another_wrapper(self, Window, calls):
        original = Window._draw_turret_aim_overlay

        def wrapped(self_, ctx):
            result = original(self_, ctx)
            calls.append("rings")
            return result
        wrapped.__wrapped__ = original
        Window._draw_turret_aim_overlay = wrapped

    def test_it_chains_with_another_wrapper_whichever_installs_first(self):
        for ours_first in (True, False):
            Window, calls = self.make_window_class()
            if ours_first:
                ta.install(RenderMixin, Window)
                self.another_wrapper(Window, calls)
            else:
                self.another_wrapper(Window, calls)
                ta.install(RenderMixin, Window)
            with patch.object(ta, "draw_world", side_effect=lambda win, ctx: calls.append("arcs")):
                Window()._draw_turret_aim_overlay(self.ctx)
            self.assertEqual(sorted(calls), ["arcs", "game", "rings"], ours_first)
            self.assertEqual(calls[0], "game", ours_first)

    def test_a_failure_in_the_flight_draw_switches_the_mod_off_and_the_game_carries_on(self):
        Window, calls = self.make_window_class()
        ta.install(RenderMixin, Window)
        with patch.object(ta, "draw_world", side_effect=RuntimeError("boom")):
            with self.assertLogs(ta.logger, "ERROR"):
                self.assertEqual(Window()._draw_turret_aim_overlay(self.ctx), "result")
        self.assertFalse(ta.enabled())


if __name__ == "__main__":
    unittest.main()
