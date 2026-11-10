"""Детали корпуса Hermes Desk: body(), cover(), gauge() и заглушка модуля module().

Мировые оси собранного корпуса: X - слева направо (вид спереди), Y - вглубь, Z - вверх.
Нижняя передняя кромка лежит на оси X. Лицо наклонено назад на TILT_DEG.

Всё, что привязано к лицу (окно, гнездо модуля, прорези), строится в "прямой" системе
(u, n, v): u = X, n - вглубь по нормали к лицу, v - вверх вдоль лица, и затем
поворачивается в мировую функцией to_world().
"""
from __future__ import annotations

import math

import cadquery as cq

from . import params as P

T = math.radians(P.TILT_DEG)
FACE_LEN = P.BODY_H / math.cos(T)                 # длина лица вдоль наклона
MU0 = P.WALL + P.FIT                              # левый край модуля (u)
MU1 = MU0 + P.MOD_W
MV1 = FACE_LEN - P.TOP_MARGIN                     # верх модуля (v)
MV0 = MV1 - P.MOD_H
N_FRONT = P.WALL                                  # стекло модуля лежит на внутренней стороне лица
N_BACK = N_FRONT + P.MOD_T


def to_world(obj: cq.Workplane) -> cq.Workplane:
    return obj.rotate((0, 0, 0), (1, 0, 0), -P.TILT_DEG)


def face_point(mx: float, my: float, depth: float) -> tuple[float, float, float]:
    """Мировая точка по координатам модуля (X вправо, Y вниз от его верхнего левого угла) и глубине."""
    u, v, n = MU0 + mx, MV1 - my, depth
    return (u, n * math.cos(T) + v * math.sin(T), -n * math.sin(T) + v * math.cos(T))


def _box(u0, u1, n0, n1, v0, v1) -> cq.Workplane:
    return cq.Workplane("XY").box(u1 - u0, n1 - n0, v1 - v0, centered=False).translate((u0, n0, v0))


def _wbox(x0, x1, y0, y1, z0, z1) -> cq.Workplane:
    return _box(x0, x1, y0, y1, z0, z1)


def _outer() -> cq.Workplane:
    pts = [(0, 0), (P.BODY_D, 0), (P.BODY_D, P.BODY_H), (P.BODY_H * math.tan(T), P.BODY_H)]
    return cq.Workplane("YZ").polyline(pts).close().extrude(P.BODY_W)


def _cavity() -> cq.Workplane:
    w, k = P.WALL, P.WALL / math.cos(T)
    lo, hi = w, P.BODY_H - w
    pts = [(lo * math.tan(T) + k, lo), (P.BODY_D + 1, lo), (P.BODY_D + 1, hi), (hi * math.tan(T) + k, hi)]
    return cq.Workplane("YZ").workplane(offset=w).polyline(pts).close().extrude(P.BODY_W - 2 * w)


def module(grow: float = 0.0) -> cq.Workplane:
    """Габаритная заглушка модуля на своём месте. grow раздувает её в стороны (для проверки посадки)."""
    solid = (cq.Workplane("XZ")
             .rect(P.MOD_W + 2 * grow, P.MOD_H + 2 * grow)
             .extrude(-P.MOD_T)
             .edges("|Y").fillet(P.MOD_R + grow)
             .translate(((MU0 + MU1) / 2, N_FRONT, (MV0 + MV1) / 2)))
    return to_world(solid)


def _rails() -> cq.Workplane:
    n0, n1 = N_FRONT - 0.2, N_FRONT + P.RAIL_H
    right_u0 = MU1 + P.FIT
    usb_v = MV1 - P.USB_Y
    rails = _box(P.WALL - 0.2, right_u0 + P.RAIL_T, n0, n1, MV1 + P.FIT, MV1 + P.FIT + P.RAIL_T)        # верх
    rails = rails.union(_box(P.WALL - 0.2, right_u0 + P.RAIL_T, n0, n1, MV0 - P.FIT - P.RAIL_T, MV0 - P.FIT))
    # правая направляющая: только ниже разъёма USB и коротко у самого верха, чтобы не давить на кнопку
    rails = rails.union(_box(right_u0, right_u0 + P.RAIL_T, n0, n1, MV0 - P.FIT, usb_v - 9.5))
    rails = rails.union(_box(right_u0, right_u0 + P.RAIL_T, n0, n1, MV1 - 7.0, MV1 + P.FIT))
    return rails


def body() -> cq.Workplane:
    outer = _outer()
    shell = outer.cut(_cavity())
    shell = shell.union(to_world(_rails()).intersect(outer))

    # окно экрана
    m = P.WINDOW_MARGIN
    window = _box(MU0 + P.SCREEN_X - m, MU0 + P.SCREEN_X + P.SCREEN_W + m, -3, P.WALL + 0.5,
                  MV1 - P.SCREEN_Y - P.SCREEN_H - m, MV1 - P.SCREEN_Y + m)
    cuts = window
    # отверстия микрофонов
    for mx, my in P.MIC_HOLES:
        hole = (cq.Workplane("XZ").center(MU0 + mx, MV1 - my).circle(P.MIC_D / 2).extrude(-(P.WALL + 3.5))
                .translate((0, -3, 0)))
        cuts = cuts.union(hole)
    # прорези динамика в левой стенке
    n_mid = N_FRONT + P.MOD_T / 2
    for i in range(P.SLOT_N):
        top = MV1 - P.SPEAKER_Y0 - 1.0 - i * P.SLOT_PITCH
        cuts = cuts.union(_box(-1, P.WALL + 0.2, n_mid - P.SLOT_LEN / 2, n_mid + P.SLOT_LEN / 2,
                               top - P.SLOT_W, top))
    # декор на правой полосе лица: две "щели дисководов" и точка-индикатор
    strip_u0, strip_u1 = MU1 + P.FIT + P.RAIL_T + 1.5, P.BODY_W - P.WALL - 1.0
    for dv in (30.0, 38.0):
        cuts = cuts.union(_box(strip_u0, strip_u1, -1, P.TEXT_DEPTH, MV0 + dv, MV0 + dv + 1.4))
    led = (cq.Workplane("XZ").center(strip_u0 + 1.5, MV0 + 22.0).circle(1.0).extrude(-(P.TEXT_DEPTH + 1))
           .translate((0, -1, 0)))
    cuts = cuts.union(led)
    # надпись под экраном
    text = (cq.Workplane("XZ").center(MU0 + P.SCREEN_X, MV0 - 9.0)
            .text("HERMES", 6.0, -P.TEXT_DEPTH, halign="left", valign="center", kind="bold", combine=False))
    shell = shell.cut(to_world(cuts)).cut(to_world(text))

    # мировые вырезы: ножки, окна защёлок, отверстия под саморезы
    for x in (10.0, P.BODY_W - 10.0):
        for y in (13.0, P.BODY_D - 10.0):
            shell = shell.cut(cq.Workplane("XY").center(x, y).circle((P.FOOT_D + 0.4) / 2)
                              .extrude(P.FOOT_DEPTH + 1).translate((0, 0, -1)))
    snap_y = P.BODY_D - P.COVER_T - P.SNAP_Y
    z0, z1 = P.SNAP_Z[0] - 0.5, P.SNAP_Z[1] + 0.5
    shell = shell.cut(_wbox(-1, P.WALL + 0.1, snap_y - 1.5, snap_y + 1.5, z0, z1))
    shell = shell.cut(_wbox(P.BODY_W - P.WALL - 0.1, P.BODY_W + 1, snap_y - 1.5, snap_y + 1.5, z0, z1))
    screw_y = P.BODY_D - P.COVER_T - P.SCREW_Y_IN
    for x in P.SCREW_X:
        shell = shell.cut(cq.Workplane("XY").center(x, screw_y).circle(P.SCREW_CLEAR_D / 2)
                          .extrude(P.WALL + 2).translate((0, 0, -1)))
    return shell.clean()


def cover() -> cq.Workplane:
    g = P.COVER_GAP
    x0, x1 = P.WALL + g, P.BODY_W - P.WALL - g
    z0, z1 = P.WALL + g, P.BODY_H - P.WALL - g
    y_in, y_out = P.BODY_D - P.COVER_T, P.BODY_D
    part = _wbox(x0, x1, y_in, y_out, z0, z1)

    # прижимные рёбра: от крышки до задней стороны модуля
    limit = _wbox(x0, x1, 0, y_in + 0.1, z0, z1)
    for fx in P.FIN_X:
        fin = _box(fx - P.FIN_T / 2, fx + P.FIN_T / 2, N_BACK + P.FIN_GAP, N_BACK + 90, MV0 + 6, MV1 - 6)
        part = part.union(to_world(fin).intersect(limit))

    # бобышки под саморезы снизу
    screw_y = y_in - P.SCREW_Y_IN
    for x in P.SCREW_X:
        boss = _wbox(x - 3.5, x + 3.5, y_in - 8.0, y_in + 0.1, z0, z0 + 8.0)
        part = part.union(boss)
    for x in P.SCREW_X:
        part = part.cut(cq.Workplane("XY").center(x, screw_y).circle(P.SCREW_PILOT_D / 2).extrude(z0 + 7.0))

    # защёлки: консоль вдоль стенки и зуб, входящий в окно стенки
    yc = y_in - P.SNAP_Y
    for side in (-1, 1):
        wall_x = x0 if side < 0 else x1                      # сторона консоли, обращённая к стенке
        inner_x = wall_x + P.SNAP_ARM_T * (1 if side < 0 else -1)
        arm = _wbox(min(wall_x, inner_x), max(wall_x, inner_x), yc - 2.0, y_in + 0.1, P.SNAP_Z[0], P.SNAP_Z[1])
        tip_x = wall_x + P.SNAP_BITE * side
        tooth = (cq.Workplane("XY").workplane(offset=P.SNAP_Z[0])
                 .polyline([(wall_x, yc - 1.3), (tip_x, yc + 0.6), (wall_x, yc + 1.2)]).close()
                 .extrude(P.SNAP_Z[1] - P.SNAP_Z[0]))
        part = part.union(arm).union(tooth)

    # штырьки-лабиринт для кабеля над вырезом
    for px, pz in ((P.CABLE_X[0] - 1.5, 13.0), (P.CABLE_X[1] + 2.0, 19.0)):
        peg = cq.Workplane("XZ").center(px, pz).circle(2.0).extrude(8.0).translate((0, y_in + 0.1, 0))
        part = part.union(peg)

    # вырез под кабель и вентиляционные прорези
    part = part.cut(_wbox(P.CABLE_X[0], P.CABLE_X[1], y_in - 0.5, y_out + 1, 0, P.WALL + P.CABLE_H))
    for i in range(5):
        z = 48.0 + i * 4.5
        part = part.cut(_wbox(17.0, 41.0, y_in - 1, y_out + 1, z, z + 1.6))
    return part.clean()


def gauge() -> cq.Workplane:
    """Плоская рамка-калибр: проверяет посадку модуля, окно экрана и отверстия микрофонов.

    Модуль кладётся в рамку экраном вниз; смотреть через окно со стороны дна рамки.
    """
    side = P.MOD_W + 2 * P.FIT
    outer = side + 2 * P.GAUGE_WALL
    part = (cq.Workplane("XY").rect(outer, outer).extrude(P.GAUGE_H)
            .edges("|Z").fillet(P.MOD_R + P.FIT + P.GAUGE_WALL))
    pocket = (cq.Workplane("XY").workplane(offset=P.GAUGE_FLOOR).rect(side, side).extrude(P.GAUGE_H)
              .edges("|Z").fillet(P.MOD_R + P.FIT))
    part = part.cut(pocket)
    half, m = P.MOD_W / 2, P.WINDOW_MARGIN
    gx = lambda mx: half - mx          # вид со стороны дна: левый край модуля слева  # noqa: E731
    gy = lambda my: half - my          # noqa: E731
    wx0, wx1 = gx(P.SCREEN_X + P.SCREEN_W + m), gx(P.SCREEN_X - m)
    wy0, wy1 = gy(P.SCREEN_Y + P.SCREEN_H + m), gy(P.SCREEN_Y - m)
    part = part.cut(_wbox(wx0, wx1, wy0, wy1, -1, P.GAUGE_FLOOR + 0.1))
    for mx, my in P.MIC_HOLES:
        part = part.cut(cq.Workplane("XY").center(gx(mx), gy(my)).circle(P.MIC_D / 2)
                        .extrude(P.GAUGE_FLOOR + 2).translate((0, 0, -1)))
    return part.clean()
