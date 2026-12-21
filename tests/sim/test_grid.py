"""Geometry conventions: range, supercover sight lines, pathing, bitmap encoding."""
from mobabench.sim.grid import Grid, in_range, line_steps

from simkit import open_map


def touched(a, b):
    cells = set()
    for c, sides in line_steps(a, b):
        cells.add(c)
        cells.update(sides)
    return cells


def test_range_is_euclidean_between_centres_and_handles_half_ranges():
    assert in_range((0, 0), (1, 1), 3)          # 1.5 covers diagonal neighbours
    assert not in_range((0, 0), (2, 0), 3)
    assert in_range((0, 0), (3, 0), 6) and not in_range((0, 0), (3, 1), 6)
    assert in_range((0, 0), (4, 4), 12) and not in_range((0, 0), (5, 4), 12)   # r6: 32<=36<41


def test_supercover_is_symmetric_for_every_pair():
    pts = [(x, y) for x in range(7) for y in range(7)]
    for a in pts:
        for b in pts:
            if a < b:
                assert touched(a, b) - {b} == touched(b, a) - {a}


def test_supercover_is_mirror_equivariant():
    w = 9
    pts = [(x, y) for x in range(w) for y in range(5)]
    mir = lambda c: (w - 1 - c[0], c[1])
    for a in pts[::3]:
        for b in pts[::2]:
            assert {mir(c) for c in touched(a, b)} == touched(mir(a), mir(b))


def test_wall_blocks_sight_both_ways_and_corner_touch_blocks():
    rows = open_map(9, 7, walls=[(4, 3)])
    g = Grid(rows)
    assert not g.los((2, 3), (6, 3)) and not g.los((6, 3), (2, 3))
    assert g.los((2, 2), (6, 2))
    assert not g.los((3, 4), (5, 2))            # diagonal straight through the wall cell
    # line from (3,3) to (4,2) is a pure diagonal step whose corner touches wall (4,3)
    assert not g.los((3, 3), (4, 2)) and not g.los((4, 2), (3, 3))
    for a in [(1, 1), (2, 5), (3, 3), (7, 5)]:
        for b in [(7, 1), (5, 3), (4, 5), (1, 3)]:
            assert g.los(a, b) == g.los(b, a)


def test_vision_mask_needs_range_and_line_of_sight():
    rows = open_map(12, 7, walls=[(5, 2), (5, 3), (5, 4)])
    g = Grid(rows)
    mask = g.vision_mask((3, 3), 16)   # sight 8
    assert mask & g.bit((3, 3)) and mask & g.bit((4, 3))
    assert mask & g.bit((5, 3))                 # the wall face itself is seen
    assert not mask & g.bit((7, 3))             # behind the wall
    assert not mask & g.bit((7, 1))             # the line clips the wall end at (5, 2)
    assert mask & g.bit((4, 1)) and mask & g.bit((4, 5))
    assert not mask & g.bit((5, 1))             # diagonal that touches the wall's corner
    assert g.vision_mask((5, 1), 16) & g.bit((9, 3))    # from the wall end, the far side
    small = g.vision_mask((3, 3), 4)   # sight 2
    assert small & g.bit((5, 3)) and not small & g.bit((6, 3)) and not small & g.bit((1, 1))


def test_bitmap_is_row_major_msb_first():
    g = Grid(open_map(6, 3))            # 18 cells -> 5 hex digits
    assert g.hex(0) == "00000"
    assert g.hex(g.bit((0, 0))) == "80000"
    assert g.hex(g.bit((3, 0))) == "10000"
    assert g.hex(g.bit((4, 0))) == "08000"
    assert g.hex(g.bit((5, 2))) == "00004"    # cell 17 -> digit 4, second bit
    assert g.cells_of(g.bit((2, 1)) | g.bit((0, 0))) == [(0, 0), (2, 1)]


def test_paths_do_not_cut_corners_or_cross_walls():
    rows = open_map(9, 7, walls=[(4, 2), (4, 3), (4, 4)])
    g = Grid(rows)
    path = g.path((3, 3), (5, 3), 0)
    assert path is not None and path[-1] == (5, 3)
    prev = (3, 3)
    for c in path:
        assert g.walkable(c)
        assert max(abs(c[0] - prev[0]), abs(c[1] - prev[1])) == 1
        if c[0] != prev[0] and c[1] != prev[1]:
            assert g.walkable((c[0], prev[1])) and g.walkable((prev[0], c[1]))
        prev = c
    # Around the wall end: every diagonal there would cut a corner, so six orthogonal steps.
    cost = sum(g.step_cost(a, b) for a, b in zip(((3, 3),) + path, path))
    assert cost == 6 * 1000


def test_path_ties_are_mirrored_between_sides():
    rows = open_map(11, 9, walls=[(5, 4), (4, 4), (6, 4), (5, 3)])
    g = Grid(rows)
    w = g.w
    mir = lambda c: (w - 1 - c[0], c[1])
    cells = [(x, y) for y in range(1, 8) for x in range(1, 10) if g.walkable((x, y))]
    for a in cells[::5]:
        for b in cells[::7]:
            if a == b:
                continue
            p0 = g.path(a, b, 0)
            p1 = g.path(mir(a), mir(b), 1)
            assert tuple(mir(c) for c in p0) == p1
    # vertical tie (straight up through a wall end): the west mover prefers its base side
    assert g.path((5, 6), (5, 2), 0) != g.path((5, 6), (5, 2), 1)


def test_unreachable_and_travel_time():
    rows = open_map(9, 5, walls=[(4, 1), (4, 2), (4, 3)])
    g = Grid(rows)
    assert g.path((2, 2), (6, 2), 0) is None
    assert not g.connected((2, 2), (6, 2))
    g2 = Grid(open_map(12, 5))
    cells = g2.path((1, 2), (6, 2), 0)
    assert len(cells) == 5
    assert g2.path_ticks((1, 2), cells, 200) == 25      # 2 cells per second
    assert g2.path_ticks((1, 2), cells, 350) == 15      # ceil(5000 / 350)
    diag = g2.path((1, 1), (3, 3), 0)
    assert g2.path_ticks((1, 1), diag, 250) == 12       # ceil(2828 / 250)
