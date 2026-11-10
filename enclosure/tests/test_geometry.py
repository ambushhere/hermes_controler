import math

import pytest

from enclosure import params as P
from enclosure import parts

T = math.radians(P.TILT_DEG)


@pytest.fixture(scope="module")
def body():
    return parts.body()


@pytest.fixture(scope="module")
def cover():
    return parts.cover()


@pytest.fixture(scope="module")
def module():
    return parts.module()


def vol(wp):
    return sum(s.Volume() for s in wp.solids().vals())


def inside(wp, point):
    return any(s.isInside(point) for s in wp.solids().vals())


def downward_faces(wp, up_y, bed_y):
    """Плоские грани, смотрящие вниз круче 45 градусов, в положении печати (ось "вверх" = +-Y)."""
    bad = []
    for f in wp.faces().vals():
        if f.geomType() != "PLANE":
            continue
        n = f.normalAt()
        bb = f.BoundingBox()
        if n.y * up_y < -0.707 and abs((bb.ymin + bb.ymax) / 2 - bed_y) > 0.05:
            bad.append((round(min(bb.xlen, bb.zlen), 2), round(max(bb.xlen, bb.zlen), 2)))
    return bad


# ---- пробная рамка -----------------------------------------------------------
def test_gauge_pocket_fits_module():
    g = parts.gauge()
    half = P.MOD_W / 2 + P.FIT
    z = P.GAUGE_FLOOR + 1.0
    assert not inside(g, (half - 0.05, 0, z)) and inside(g, (half + 0.05, 0, z))
    assert not inside(g, (0, half - 0.05, z)) and inside(g, (0, half + 0.05, z))


def test_gauge_is_small():
    g = parts.gauge()
    bb = g.val().BoundingBox()
    assert bb.zlen <= 4.0 and vol(g) <= 4000


def test_gauge_exports(tmp_path):
    from enclosure import build
    paths = build.export("gauge", parts.gauge(), tmp_path)
    assert all(p.exists() and p.stat().st_size > 500 for p in paths)
    assert {p.suffix for p in paths} == {".stl", ".step"}
    assert parts.gauge().val().isValid()


# ---- корпус ------------------------------------------------------------------
def test_outer_bbox(body):
    bb = body.val().BoundingBox()
    assert 71.5 <= bb.xlen <= 72.5
    assert 75.5 <= bb.zlen <= 76.5
    assert 69.5 <= bb.ylen <= 70.5


def test_face_tilt_is_18deg(body):
    # сразу перед наклонной передней плоскостью - пусто, сразу за ней - материал
    for z in (4.0, 10.0, 74.0):
        y_face = z * math.tan(T)
        assert not inside(body, (20.0, y_face - 0.2, z))
        assert inside(body, (20.0, y_face + 1.0, z))


def test_min_wall_thickness(body):
    assert P.WALL >= 2.0
    mid_y, mid_z = 50.0, 60.0
    for depth in (0.1, P.WALL - 0.1):
        assert inside(body, (36.0, mid_y, depth)), "дно"
        assert inside(body, (36.0, mid_y, P.BODY_H - depth)), "верх"
        assert inside(body, (P.BODY_W - depth, mid_y, mid_z)), "правая стенка"
        assert inside(body, (depth, mid_y, 68.0)), "левая стенка"
    assert not inside(body, (36.0, mid_y, P.WALL + 0.2))
    assert not inside(body, (36.0, mid_y, P.BODY_H - P.WALL - 0.2))


def test_back_is_open(body):
    assert not inside(body, (36.0, P.BODY_D - 0.5, 38.0))


def test_no_overhang_over_45deg_face_down(body):
    printed = body.rotate((0, 0, 0), (1, 0, 0), P.TILT_DEG)      # лицо ложится на плоскость Y=0
    too_wide = [d for d in downward_faces(printed, up_y=1, bed_y=0.0) if d[0] > 8.0]
    assert too_wide == []


def test_module_envelope_fits(body, module):
    assert vol(body.intersect(module)) < 0.5
    grown = parts.module(grow=P.FIT + 0.25)       # на 0.25 больше зазора: должен упереться в гнездо
    assert vol(body.intersect(grown)) > 5.0


def test_window_shows_whole_screen(body):
    for sx, sy in ((0, 0), (P.SCREEN_W, 0), (0, P.SCREEN_H), (P.SCREEN_W, P.SCREEN_H),
                   (P.SCREEN_W / 2, P.SCREEN_H / 2)):
        p = parts.face_point(P.SCREEN_X + sx, P.SCREEN_Y + sy, depth=P.WALL / 2)
        assert not inside(body, p)


def test_window_does_not_cover_mics(body):
    for mx, my in P.MIC_HOLES:
        assert not inside(body, parts.face_point(mx, my, depth=P.WALL / 2))
        assert inside(body, parts.face_point(mx + P.MIC_D, my, depth=P.WALL / 2))   # рядом - материал


def test_speaker_slots_open_left_wall(body):
    hits = 0
    for i in range(200):
        y = P.SPEAKER_Y0 + (P.SPEAKER_Y1 - P.SPEAKER_Y0) * i / 199
        p = parts.face_point(0, y, depth=P.WALL + P.MOD_T / 2)
        if not inside(body, (1.0, p[1], p[2])):
            hits += 1
    assert 200 * 0.25 < hits < 200 * 0.6        # прорези открывают 25-60 % высоты решётки


def test_power_button_not_pressed(body):
    p = parts.face_point(P.MOD_W + P.FIT + P.RAIL_T / 2, P.POWER_BTN_Y, depth=P.WALL + 5)
    assert not inside(body, p)


def test_usb_plug_room(body):
    assert P.PLUG_ROOM >= 13.0
    p = parts.face_point(P.MOD_W, P.USB_Y, depth=P.WALL + P.MOD_T / 2)
    for dx in (1.0, 6.0, P.PLUG_ROOM - 0.5):
        assert not inside(body, (p[0] + dx, p[1], p[2]))
    assert inside(body, (p[0] + P.PLUG_ROOM + 0.5, p[1], p[2]))


def test_single_solid_and_valid(body):
    assert len(body.solids().vals()) == 1 and body.val().isValid()


# ---- крышка ------------------------------------------------------------------
def test_cover_single_valid_solid(cover):
    assert len(cover.solids().vals()) == 1 and cover.val().isValid()


def test_cover_fits_body_with_clearance(body, cover):
    assert vol(body.intersect(cover)) < 0.01
    y = P.BODY_D - P.COVER_T / 2
    assert not inside(cover, (P.WALL + 0.1, y, 20.0))
    assert inside(cover, (P.WALL + 0.4, y, 20.0))
    assert not inside(cover, (36.0, y, P.BODY_H - P.WALL - 0.1))
    assert inside(cover, (36.0, y, P.BODY_H - P.WALL - 0.4))


def test_cover_ribs_touch_module(cover, module):
    assert vol(cover.intersect(module)) < 0.01
    pushed = module.translate((0, 0.35 * math.cos(T), -0.35 * math.sin(T)))   # на 0.35 вглубь по нормали
    assert vol(cover.intersect(pushed)) > 0.01


def test_snaps_engage_wall_windows(body, cover):
    y = P.BODY_D - P.COVER_T - P.SNAP_Y
    z = sum(P.SNAP_Z) / 2
    for x in (P.WALL - 0.3, P.BODY_W - P.WALL + 0.3):
        assert not inside(body, (x, y, z)), "в стенке должно быть окно"
        assert inside(cover, (x, y + 0.3, z)), "зуб защёлки должен входить в окно"


def test_cable_slot_width(cover):
    assert 4.0 <= P.CABLE_X[1] - P.CABLE_X[0] <= 5.0
    y = P.BODY_D - P.COVER_T / 2
    assert not inside(cover, (sum(P.CABLE_X) / 2, y, P.WALL + 2.0))
    assert inside(cover, (P.CABLE_X[0] - 1.0, y, P.WALL + 2.0))


def test_screw_holes_align_with_bosses(body, cover):
    y = P.BODY_D - P.COVER_T - P.SCREW_Y_IN
    for x in P.SCREW_X:
        assert not inside(body, (x, y, P.WALL / 2)), "отверстие в дне"
        assert not inside(cover, (x, y, P.WALL + 3.0)), "направляющее отверстие в бобышке"
        assert inside(cover, (x + 2.5, y, P.WALL + 3.0)), "тело бобышки"


def test_cover_prints_flat_without_supports(cover):
    too_wide = [d for d in downward_faces(cover, up_y=-1, bed_y=P.BODY_D) if d[0] > 8.0]
    assert too_wide == []


def test_build_writes_all_outputs(tmp_path):
    from enclosure import build
    build.main(tmp_path)
    names = {p.name for p in tmp_path.iterdir()}
    assert {"body.stl", "body.step", "cover.stl", "cover.step", "gauge.stl", "gauge.step",
            "assembly.svg"} <= names
