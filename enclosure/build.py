"""Экспорт деталей корпуса: STL (в положении для печати), STEP (в собранном положении), SVG сборки.

    python -m enclosure.build            -> enclosure/out/
"""
from __future__ import annotations

import sys
from pathlib import Path

import cadquery as cq
from cadquery import exporters

from . import params as P
from . import parts

OUT = Path(__file__).resolve().parent / "out"


def print_pose(name: str, wp: cq.Workplane) -> cq.Workplane:
    """Повернуть деталь так, как она ложится на стол принтера (Z вверх, опорная грань на Z=0)."""
    if name == "body":       # лицом вниз
        return wp.rotate((0, 0, 0), (1, 0, 0), P.TILT_DEG + 90)
    if name == "cover":      # наружной стороной вниз
        return wp.rotate((0, 0, 0), (1, 0, 0), -90).translate((0, 0, P.BODY_D))
    return wp


def export(name: str, wp: cq.Workplane, outdir: Path) -> list[Path]:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stl, step = outdir / f"{name}.stl", outdir / f"{name}.step"
    exporters.export(print_pose(name, wp), str(stl), tolerance=0.02, angularTolerance=0.1)
    exporters.export(wp, str(step))
    return [stl, step]


def _view(shapes, yaw: float, pitch: float) -> cq.Workplane:
    """Собрать детали в одну сцену и повернуть её к зрителю.

    Экспорт SVG в CadQuery задаёт только направление взгляда, а "верх" выбирает сам, поэтому
    сцена поворачивается заранее: зритель смотрит вдоль -Z, мировая Z остаётся верхом картинки.
    yaw - поворот вокруг вертикали (0 = вид спереди, 180 = сзади), pitch - взгляд сверху.
    """
    scene = cq.Workplane("XY").newObject([cq.Compound.makeCompound([s.val() for s in shapes])])
    centre = (P.BODY_W / 2, P.BODY_D / 2, P.BODY_H / 2)
    scene = scene.translate(tuple(-c for c in centre))
    scene = scene.rotate((0, 0, 0), (0, 0, 1), yaw)
    scene = scene.rotate((0, 0, 0), (1, 0, 0), -90 + pitch)
    return scene


def _svg(scene: cq.Workplane, path: Path) -> None:
    exporters.export(scene, str(path), opt={
        "width": 900, "height": 700, "marginLeft": 60, "marginTop": 60,
        "projectionDir": (0, 0, 1), "showAxes": False, "showHidden": False,
        "strokeWidth": 0.35, "strokeColor": (30, 30, 30),
    })


def main(outdir: Path = OUT) -> None:
    outdir = Path(outdir)
    body, cover, gauge, module = parts.body(), parts.cover(), parts.gauge(), parts.module()
    for name, wp in (("body", body), ("cover", cover), ("gauge", gauge)):
        for path in export(name, wp, outdir):
            print("wrote", path)
    _svg(_view([body, module], yaw=28, pitch=18), outdir / "assembly.svg")                    # спереди
    _svg(_view([body, module, cover.translate((0, 40, 0))], yaw=205, pitch=18),
         outdir / "assembly_back.svg")                                                        # сзади, крышка отодвинута
    _svg(_view([cover], yaw=35, pitch=20), outdir / "cover_inside.svg")                       # крышка изнутри
    print("wrote", outdir / "assembly.svg")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
