"""Fixed cutaway of the founding nest.

Coordinates are (u, d): u across the slice, d down from the ground line.
Open space is the union of chamber rectangles and the short joins between them.
"""

from typing import List, Optional, Sequence, Tuple
import math

from entities.ant import Ant, AntCaste, Locus, NestGoal


Bounds = Tuple[float, float, float, float]


class Chamber:
    """Axis-aligned room or corridor in the cutaway."""

    def __init__(self, kind: str, center: Tuple[float, float], width: float, height: float):
        self.kind = kind
        self.center = (float(center[0]), float(center[1]))
        self.width = float(width)
        self.height = float(height)

    @property
    def bounds(self) -> Bounds:
        cx, cy = self.center
        return (
            cx - self.width / 2.0,
            cy - self.height / 2.0,
            cx + self.width / 2.0,
            cy + self.height / 2.0,
        )

    def contains(self, u: float, d: float) -> bool:
        left, top, right, bottom = self.bounds
        return left <= u <= right and top <= d <= bottom


class Nest:
    """Founding nest: mouth, shaft, garden, brood, dump, and the joins between them."""

    WIDTH = 400.0
    DEPTH = 520.0
    ENTRANCE = (200.0, 0.0)

    # More specific rooms win when rectangles touch.
    _KIND_PRIORITY = ("garden", "brood", "dump", "mouth", "shaft", "join")

    def __init__(self, chambers: Sequence[Chamber]):
        self.chambers: List[Chamber] = list(chambers)

    @classmethod
    def founding(cls) -> "Nest":
        """The phase-1 layout. Joins are rectangles so carriers can reach each room."""
        rooms = [
            Chamber("mouth", (200.0, 12.0), 36.0, 24.0),
            Chamber("shaft", (200.0, 150.0), 28.0, 260.0),
            Chamber("garden", (110.0, 160.0), 120.0, 90.0),
            Chamber("brood", (300.0, 210.0), 110.0, 80.0),
            Chamber("dump", (200.0, 340.0), 90.0, 50.0),
            # Garden's right edge is u=170. Shaft's left edge is u=186.
            Chamber("join", (178.0, 160.0), 16.0, 28.0),
            # Shaft's right edge is u=214. Brood's left edge is u=245.
            Chamber("join", (229.5, 210.0), 31.0, 28.0),
            # Shaft bottom is d=280. Dump top is d=315.
            Chamber("join", (200.0, 297.5), 28.0, 35.0),
        ]
        return cls(rooms)

    def chamber(self, kind: str) -> Chamber:
        for room in self.chambers:
            if room.kind == kind:
                return room
        raise KeyError(kind)

    def contains(self, u: float, d: float) -> bool:
        if u < 0.0 or d < 0.0 or u > self.WIDTH or d > self.DEPTH:
            return False
        return any(room.contains(u, d) for room in self.chambers)

    def chamber_at(self, u: float, d: float) -> Optional[str]:
        """Kind of open space at this point. Rooms beat shafts and joins."""
        hits = [room.kind for room in self.chambers if room.contains(u, d)]
        if not hits:
            return None
        for kind in self._KIND_PRIORITY:
            if kind in hits:
                return kind
        return hits[0]

    def goal_point(self, goal: Optional[NestGoal]) -> Optional[Tuple[float, float]]:
        if goal == NestGoal.GARDEN:
            return self.chamber("garden").center
        if goal == NestGoal.BROOD:
            return self.chamber("brood").center
        if goal == NestGoal.MOUTH:
            return self.ENTRANCE
        return None

    def brood_slot(self, index: int) -> Tuple[float, float]:
        """A point inside the brood chamber for an egg or pupa."""
        left, top, right, bottom = self.chamber("brood").bounds
        inset = 10.0
        cols = 6
        col = index % cols
        row = index // cols
        usable_w = (right - left) - 2.0 * inset
        u = left + inset + (col + 0.5) * (usable_w / cols)
        d = top + inset + row * 16.0
        d = min(d, bottom - inset)
        return (u, d)

    def step(self, ant: Ant, dt: float) -> None:
        """Move one nest ant toward her goal without crossing soil."""
        if ant.locus != Locus.NEST:
            return
        goal = self.goal_point(ant.nest_goal)
        if goal is None or dt <= 0.0:
            return
        # max_velocity is pixels per frame at 60 FPS.
        speed = max(float(ant._max_velocity), 0.0) * 60.0
        remaining = speed * dt
        while remaining > 0.0:
            step_len = min(4.0, remaining)
            remaining -= step_len
            if not self._advance(ant, goal, step_len):
                break

    def _advance(self, ant: Ant, goal: Tuple[float, float], dist: float) -> bool:
        ux = float(ant.nest_u)
        ud = float(ant.nest_d)
        gx, gd = goal
        dx = gx - ux
        dy = gd - ud
        mag = math.hypot(dx, dy)
        if mag <= 1.5:
            if self.contains(gx, gd):
                ant.nest_u = gx
                ant.nest_d = gd
            return False
        options = (
            (ux + dx / mag * dist, ud + dy / mag * dist),
            (ux + math.copysign(dist, dx), ud),
            (ux, ud + math.copysign(dist, dy)),
        )
        for nx, ny in options:
            if not self.contains(nx, ny):
                continue
            if math.hypot(gx - nx, gd - ny) < mag:
                ant.nest_u = nx
                ant.nest_d = ny
                return True
        return False


def forages(caste: AntCaste) -> bool:
    """Nurses stay with the garden. Every other caste walks back out."""
    return caste != AntCaste.NURSE
