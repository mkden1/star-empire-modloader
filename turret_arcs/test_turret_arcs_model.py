"""The geometry behind the Turret Layout's ARC RANGE view (turret_arcs_model.py), on a real ship's mounts."""
import math
import unittest

import turret_arcs_model as m


def mount(index, kind, x, y, facing, half, reach, weapon, dps, lo=None):
    """A server hardpoint: arcs are symmetric (+-half) unless *lo* is given."""
    return {"index": index, "kind": kind, "x": x, "y": y, "facing": float(facing),
            "min_angle": -180.0, "max_angle": 180.0,
            "effective_min_angle": -half if lo is None else lo, "effective_max_angle": half,
            "effective_range": reach, "effective_dps": dps, "weapon_type": weapon,
            "weapon_def": {"display_name": weapon.replace("_", " ").title()} if weapon else None}


# The Cairnlord's thirteen mounts: two point defence, a front pair, four on each flank group, one all-round in the middle.
CAIRNLORD = [
    mount(0, "point_defense", 405.4, 0.0, 0, 202.5, 1500.0, "wisplight_laser", 4848),
    mount(1, "point_defense", -405.4, 0.0, 180, 202.5, 1500.0, "wisplight_laser", 4848),
    mount(2, "standard", 293.9, 76.2, 0, 64.59, 8296.3, "kings_thumper", 81262),
    mount(3, "standard", 293.9, -76.2, 0, 64.59, 8296.3, "kings_thumper", 81262),
    mount(4, "standard", 86.2, 149.1, 90, 65.36, 10447.2, "kings_siege_cannon", 97452),
    mount(5, "standard", 86.2, -149.1, 270, 65.36, 10447.2, "kings_siege_cannon", 97452),
    mount(6, "standard", -13.3, 149.1, 90, 65.36, 10447.2, "kings_siege_cannon", 97452),
    mount(7, "standard", -13.3, -149.1, 270, 65.36, 10447.2, "kings_siege_cannon", 97452),
    mount(8, "standard", -119.3, 158.0, 90, 50.36, 9454.6, "kings_thumper", 115449),
    mount(9, "standard", -119.3, -158.0, 270, 50.36, 9454.6, "kings_thumper", 115449),
    mount(10, "standard", -266.2, 162.4, 90, 50.36, 9454.6, "kings_thumper", 115449),
    mount(11, "standard", -266.2, -162.4, 270, 50.36, 9454.6, "kings_thumper", 115449),
    mount(12, "standard", 156.9, 0.0, 0, 263.8, 9280.3, "kings_siege_cannon", 73196),
]


class MountTests(unittest.TestCase):
    def test_every_loaded_mount_becomes_a_mount_in_the_servers_order(self):
        mounts, skipped = m.mounts_from(CAIRNLORD)
        self.assertEqual([mount.index for mount in mounts], list(range(13)))
        self.assertEqual(skipped, 0)
        thumper = mounts[2]
        self.assertEqual((thumper.name, thumper.reach, thumper.facing, thumper.lo, thumper.hi),
                         ("Kings Thumper", 8296.3, 0.0, -64.59, 64.59))
        self.assertTrue(mounts[0].point_defense)
        self.assertFalse(thumper.point_defense)

    def test_an_arc_wider_than_the_game_allows_is_a_full_circle(self):
        mounts, _ = m.mounts_from(CAIRNLORD)
        self.assertTrue(mounts[12].full_circle)          # +-263.8 deg
        self.assertTrue(mounts[0].full_circle)           # +-202.5 deg
        self.assertFalse(mounts[2].full_circle)
        self.assertAlmostEqual(mounts[2].span, 129.18)

    def test_empty_mounts_and_mounts_without_a_reach_are_counted_not_drawn(self):
        rows = [mount(0, "standard", 0, 0, 0, 90, 900.0, None, 0),
                mount(1, "standard", 0, 0, 0, 90, 0.0, "railgun", 0),
                mount(2, "standard", 0, 0, 0, 90, 900.0, "railgun", 10), "junk", None]
        mounts, skipped = m.mounts_from(rows)
        self.assertEqual([mount.index for mount in mounts], [2])
        self.assertEqual(skipped, 2)
        self.assertEqual(m.mounts_from(None), ([], 0))

    def test_an_older_server_without_effective_angles_uses_the_raw_ones(self):
        row = {"index": 3, "x": 0, "y": 0, "facing": 0, "min_angle": -30, "max_angle": 45, "effective_range": 500,
               "weapon_type": "railgun"}
        mounts, _ = m.mounts_from([row])
        self.assertEqual((mounts[0].lo, mounts[0].hi), (-30.0, 45.0))


class ScreenGeometryTests(unittest.TestCase):
    def test_forward_is_up_and_right_is_right(self):
        self.assertEqual(m.to_screen(100, 0, (500, 400), 2.0), (500.0, 200.0))
        self.assertEqual(m.to_screen(0, 100, (500, 400), 2.0), (700.0, 400.0))

    def test_the_two_directions_agree(self):
        centre, scale = (310.0, 220.0), 0.037
        for point in ((1200.0, -800.0), (-50.0, 9000.0), (0.0, 0.0)):
            sx, sy = m.to_screen(*point, centre, scale)
            back = m.to_world(sx, sy, centre, scale)
            self.assertAlmostEqual(back[0], point[0])
            self.assertAlmostEqual(back[1], point[1])

    def test_a_wedge_starts_at_the_mount_and_ends_at_the_reach(self):
        mounts, _ = m.mounts_from(CAIRNLORD)
        right_hand = mounts[4]                            # faces 90 deg (right), +-65 deg
        centre, scale = (0.0, 0.0), 0.01
        points = m.wedge_points(right_hand, centre, scale)
        origin = m.to_screen(right_hand.x, right_hand.y, centre, scale)
        self.assertEqual(points[0], origin)
        for x, y in points[1:]:
            self.assertAlmostEqual(math.hypot(x - origin[0], y - origin[1]), right_hand.reach * scale, places=6)
        middle = points[1:][len(points[1:]) // 2]
        self.assertGreater(middle[0], origin[0] + right_hand.reach * scale * 0.9)     # points to the right
        self.assertAlmostEqual(middle[1], origin[1], delta=right_hand.reach * scale * 0.06)

    def test_a_full_circle_has_no_mount_point_and_a_ring_instead(self):
        mounts, _ = m.mounts_from(CAIRNLORD)
        all_round = mounts[12]
        points = m.wedge_points(all_round, (0.0, 0.0), 0.01)
        self.assertNotEqual(points[0], m.to_screen(all_round.x, all_round.y, (0.0, 0.0), 0.01))
        centre, radius = m.circle_of(all_round, (100.0, 100.0), 0.01)
        self.assertAlmostEqual(radius, 92.803)
        self.assertEqual(centre, (100.0, 100.0 - 156.9 * 0.01))

    def test_the_number_sits_on_the_far_edge_in_the_middle_of_the_arc(self):
        mounts, _ = m.mounts_from(CAIRNLORD)
        front = mounts[2]
        x, y = m.label_point(front, (0.0, 0.0), 0.01)
        origin = m.to_screen(front.x, front.y, (0.0, 0.0), 0.01)
        self.assertAlmostEqual(x, origin[0])
        self.assertAlmostEqual(y, origin[1] - front.reach * 0.01)
        pulled = m.label_point(front, (0.0, 0.0), 0.01, inset=10)
        self.assertAlmostEqual(pulled[1], y + 10)


class ScaleTests(unittest.TestCase):
    def test_the_farthest_edge_just_fits_the_canvas(self):
        mounts, _ = m.mounts_from(CAIRNLORD)
        scale = m.fit_scale(mounts, 600, 400)
        farthest = m.reach_of(mounts)
        self.assertAlmostEqual(farthest * scale, 200 * 0.92)
        self.assertGreater(farthest, 10447.2)
        self.assertEqual(m.fit_scale([], 600, 400), 1.0)

    def test_rings_are_round_numbers_at_least_the_minimum_apart(self):
        for scale in (0.0258, 0.001, 0.4, 1.0, 12.0, 0.00007):
            step = m.ring_step(scale, 64)
            self.assertGreaterEqual(step * scale, 64 - 1e-9, scale)
            magnitude = 10 ** math.floor(math.log10(step))
            self.assertIn(round(step / magnitude, 6), (1.0, 2.0, 5.0), (scale, step))
            self.assertLess(step * scale, 64 * 2.6, scale)

    def test_distances_and_damage_read_like_the_hud(self):
        self.assertEqual(m.units(9571.8), "9,572")
        self.assertEqual(m.units(12000), "12k")
        self.assertEqual(m.units(500), "500")
        self.assertEqual(m.dps_text(55243.27), "55k")
        self.assertEqual(m.dps_text(1_234_000), "1.23M")
        self.assertEqual(m.dps_text(812), "812")
        self.assertEqual([m.short_units(v) for v in (500, 2000, 2500, 10000)], ["500", "2k", "2.5k", "10k"])


class ReachTests(unittest.TestCase):
    def setUp(self):
        self.mounts, _ = m.mounts_from(CAIRNLORD)

    def numbers(self, forward, right, mounts=None):
        return [mount.index for mount in m.covering(mounts or self.mounts, forward, right)]

    def test_straight_ahead_only_the_front_pair_and_the_all_round_turret_reach(self):
        self.assertEqual(self.numbers(7000, 0), [2, 3, 12])           # the flank groups face 90 deg, +-65 / +-50

    def test_off_the_nose_the_flank_turrets_join_in(self):
        # 50 degrees right of the nose, 6,000 out: the right-hand front mount (65 deg either side of its 0 deg facing
        # reaches it too), the right flank groups face 90 deg (+-65 / +-50): 50 deg is inside 25..155 and 40..140.
        forward = 6000 * math.cos(math.radians(50))
        right = 6000 * math.sin(math.radians(50))
        reached = self.numbers(forward, right)
        for index in (2, 3, 4, 6, 8, 10, 12):
            self.assertIn(index, reached)
        for index in (5, 7, 9, 11):                                   # the left-hand side faces away
            self.assertNotIn(index, reached)

    def test_nothing_reaches_past_its_range_or_behind_a_front_gun(self):
        self.assertEqual(self.numbers(20000, 0), [])
        behind = self.numbers(-5000, 0)
        self.assertNotIn(2, behind)
        self.assertNotIn(3, behind)
        self.assertIn(12, behind)                                     # full circle

    def test_point_defence_reaches_all_round_but_only_close_in(self):
        astern = self.numbers(-1800, 0)                               # 1,395 from the stern gun, 2,205 from the bow one
        self.assertIn(1, astern)
        self.assertNotIn(0, astern)
        ahead = self.numbers(1800, 0)
        self.assertIn(0, ahead)
        self.assertNotIn(1, ahead)
        self.assertNotIn(0, self.numbers(2400, 100))                  # past 1,500 from the bow gun

    def test_an_arc_that_crosses_the_back_is_read_across_plus_minus_180(self):
        rear = m.Mount(1, "x", False, 0.0, 0.0, 180.0, -60.0, 60.0, 1000.0, 0.0)
        for bearing, expected in ((180, True), (-170, True), (130, True), (-125, True), (121, True),
                                  (100, False), (-100, False), (0, False)):
            point = (math.cos(math.radians(bearing)) * 500, math.sin(math.radians(bearing)) * 500)
            self.assertEqual(m.reaches(rear, *point), expected, bearing)
        wide = m.Mount(2, "x", False, 0.0, 0.0, 0.0, -200.0, 100.0, 1000.0, 0.0)     # an arc that overshoots -180
        self.assertTrue(m.reaches(wide, math.cos(math.radians(170)) * 500, math.sin(math.radians(170)) * 500))
        self.assertFalse(m.reaches(wide, math.cos(math.radians(120)) * 500, math.sin(math.radians(120)) * 500))

    def test_the_mount_itself_is_reached(self):
        self.assertTrue(m.reaches(self.mounts[2], self.mounts[2].x, self.mounts[2].y))

    def test_bearing_and_distance(self):
        self.assertEqual(m.bearing_and_distance(100.0, 0.0), (0.0, 100.0))
        bearing, distance = m.bearing_and_distance(0.0, 300.0)
        self.assertAlmostEqual(bearing, 90.0)
        self.assertAlmostEqual(distance, 300.0)
        self.assertAlmostEqual(m.bearing_and_distance(-100.0, -100.0)[0], 225.0)


class TooltipHelperTests(unittest.TestCase):
    def test_the_ships_frame_undoes_the_mounts_turn(self):
        for angle in (0.0, 33.0, 90.0, 181.0, 270.0, 359.0):
            for forward, right in ((50.0, 10.0), (-400.0, 150.0), (0.0, 0.0), (9000.0, -3000.0)):
                x, y = m.hardpoint_world(1000.0, 2000.0, angle, forward, right)
                back = m.ship_frame(angle, x - 1000.0, y - 2000.0)
                self.assertAlmostEqual(back[0], forward, places=6)
                self.assertAlmostEqual(back[1], right, places=6)

    def test_the_rows_are_biggest_damage_first_and_say_how_many_were_left_out(self):
        mounts, _ = m.mounts_from(CAIRNLORD)
        rows, more = m.tip_rows(mounts, limit=4)
        self.assertEqual(len(rows), 4)
        self.assertEqual(more, len(mounts) - 4)
        self.assertEqual([row[2] for row in rows], sorted((row[2] for row in rows), reverse=True))
        self.assertEqual(m.tip_rows([], limit=4), ([], 0))
        every, none_left = m.tip_rows(mounts, limit=99)
        self.assertEqual((len(every), none_left), (len(mounts), 0))


class FlightGeometryTests(unittest.TestCase):
    def test_a_mount_turns_with_the_ship_the_way_the_games_overlay_has_it(self):
        # Ship at (100, 200) heading 0: forward is up the screen, i.e. toward smaller y; right is larger x.
        self.assertEqual(m.hardpoint_world(100.0, 200.0, 0.0, 50.0, 10.0), (110.0, 150.0))
        x, y = m.hardpoint_world(100.0, 200.0, 90.0, 50.0, 10.0)      # heading 90: forward is now larger x, right is larger y
        self.assertAlmostEqual(x, 150.0)
        self.assertAlmostEqual(y, 210.0)
        self.assertEqual(m.hardpoint_world(100.0, 200.0, 33.0, 0.0, 0.0), (100.0, 200.0))

    def test_segments_get_shorter_as_the_arc_gets_bigger_within_bounds(self):
        self.assertEqual(m.arc_step_degrees(0), 6.0)
        self.assertEqual(m.arc_step_degrees(20), 6.0)
        self.assertLess(m.arc_step_degrees(2000), m.arc_step_degrees(200))
        self.assertEqual(m.arc_step_degrees(10_000_000), 0.5)

    def test_a_sweep_runs_from_one_heading_to_the_other_at_the_radius(self):
        points = m.sweep_points((100.0, 100.0), 50.0, 0.0, 90.0)
        self.assertAlmostEqual(points[0][0], 100.0)
        self.assertAlmostEqual(points[0][1], 50.0)                    # heading 0 is up
        self.assertAlmostEqual(points[-1][0], 150.0)
        self.assertAlmostEqual(points[-1][1], 100.0)                  # heading 90 is right
        for x, y in points:
            self.assertAlmostEqual(math.hypot(x - 100.0, y - 100.0), 50.0)
        self.assertLessEqual(len(m.sweep_points((0.0, 0.0), 1e7, 0.0, 360.0)), 760)

    def test_a_circle_is_on_screen_only_if_some_of_it_shows(self):
        self.assertTrue(m.circle_on_screen((100, 100), 80, 800, 600))
        self.assertTrue(m.circle_on_screen((100, 100), 20, 800, 600))         # wholly inside the screen: all of it shows
        self.assertFalse(m.circle_on_screen((400, 300), 5000, 800, 600))      # bigger than the screen on every side
        self.assertFalse(m.circle_on_screen((-3000, 300), 100, 800, 600))     # far off to the side
        self.assertTrue(m.circle_on_screen((400, 300), 450, 800, 600))


if __name__ == "__main__":
    unittest.main()
