"""The ARC RANGE view on the real Turret Layout panel (software surface): the switch, the view, the clicks, the hooks."""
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


if __name__ == "__main__":
    unittest.main()
