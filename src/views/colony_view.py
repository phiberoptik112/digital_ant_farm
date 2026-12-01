"""Draw the surface mound and the nest cutaway.

Screen mapping for the cutaway: u=200 sits on the middle of the playfield,
and d grows downward from the ground line.
"""

from typing import Tuple

import pygame

from entities.ant import AntCaste, Locus
from entities.colony import Colony


PLAYFIELD_RIGHT = 820
GROUND_Y = 70
# screen_x = ORIGIN_X + u, so u=200 lands at x=410.
ORIGIN_X = 210
GARDEN_DISPLAY_CAP = 500.0

SKY = (118, 164, 196)
SOIL = (92, 64, 42)
ROOM = (168, 126, 86)
ROOM_EDGE = (92, 68, 46)
FUNGUS = (214, 196, 140)
GRASS = (70, 110, 62)
MOUND = (139, 69, 19)
ENTRANCE = (24, 18, 14)
QUEEN_COLOR = (212, 175, 55)
EGG_COLOR = (245, 245, 240)
PUPA_COLOR = (186, 150, 96)


def nest_to_screen(u: float, d: float) -> Tuple[int, int]:
    return (int(round(ORIGIN_X + u)), int(round(GROUND_Y + d)))


def garden_fill_ratio(colony: Colony) -> float:
    """How full the fungus pad looks. The 81,000 store is not the scale."""
    stock = getattr(colony, "garden_stock", None)
    if stock is not None:
        cap = float(getattr(colony, "garden_cap", GARDEN_DISPLAY_CAP))
        if cap <= 0.0:
            return 0.0
        return max(0.0, min(1.0, float(stock) / cap))
    return max(0.0, min(1.0, colony.total_food_collected / GARDEN_DISPLAY_CAP))


def draw_surface_mound(screen: pygame.Surface, colony: Colony) -> None:
    """A low mound and a dark entrance. The disc no longer stands in for the nest."""
    cx, cy = int(colony.position[0]), int(colony.position[1])
    pygame.draw.ellipse(screen, MOUND, (cx - 28, cy - 12, 56, 24))
    pygame.draw.circle(screen, ENTRANCE, (cx, cy), 6)
    pygame.draw.circle(screen, (90, 58, 32), (cx, cy), 6, 1)


def draw_colony_cutaway(screen: pygame.Surface, colony: Colony, font: pygame.font.Font) -> None:
    """Side view of the founding nest, in the playfield left of the queen panel."""
    width = PLAYFIELD_RIGHT
    height = screen.get_height()
    pygame.draw.rect(screen, SKY, (0, 0, width, GROUND_Y))
    pygame.draw.rect(screen, SOIL, (0, GROUND_Y, width, height - GROUND_Y))
    pygame.draw.rect(screen, GRASS, (0, GROUND_Y - 8, width, 8))

    for room in colony.nest.chambers:
        left, top, right, bottom = room.bounds
        rect = pygame.Rect(
            int(round(ORIGIN_X + left)),
            int(round(GROUND_Y + top)),
            int(round(right - left)),
            int(round(bottom - top)),
        )
        pygame.draw.rect(screen, ROOM, rect)
        pygame.draw.rect(screen, ROOM_EDGE, rect, 2)

    _draw_fungus(screen, colony)
    _draw_brood(screen, colony)
    _draw_queen(screen, colony)
    _draw_nest_ants(screen, colony)
    _draw_room_labels(screen, colony, font)

    title = font.render("Colony  (V returns to the surface)", True, (240, 236, 220))
    screen.blit(title, (ORIGIN_X, 16))


def _draw_fungus(screen: pygame.Surface, colony: Colony) -> None:
    garden = colony.nest.chamber("garden")
    ratio = garden_fill_ratio(colony)
    span = 0.15 + 0.7 * ratio
    width = max(8, int(garden.width * span))
    height = max(6, int(garden.height * span))
    cx, cy = nest_to_screen(*garden.center)
    rect = pygame.Rect(0, 0, width, height)
    rect.center = (cx, cy)
    green = int(40 * (1.0 - ratio))
    color = (
        min(255, FUNGUS[0] - green),
        min(255, FUNGUS[1] + int(20 * (1.0 - ratio))),
        FUNGUS[2],
    )
    pygame.draw.ellipse(screen, color, rect)


def _draw_brood(screen: pygame.Surface, colony: Colony) -> None:
    for egg in colony.eggs:
        if "u" not in egg:
            continue
        pygame.draw.circle(screen, EGG_COLOR, nest_to_screen(egg["u"], egg["d"]), 3)
    for pupa in colony.pupae:
        if "u" not in pupa:
            continue
        pygame.draw.circle(screen, PUPA_COLOR, nest_to_screen(pupa["u"], pupa["d"]), 4)


def _draw_queen(screen: pygame.Surface, colony: Colony) -> None:
    center = nest_to_screen(*colony.queen_position)
    pygame.draw.circle(screen, QUEEN_COLOR, center, 10)
    pygame.draw.circle(screen, (120, 90, 20), center, 10, 2)


def _draw_nest_ants(screen: pygame.Surface, colony: Colony) -> None:
    for ant in colony.get_ants():
        if ant.locus != Locus.NEST:
            continue
        center = nest_to_screen(ant.nest_u, ant.nest_d)
        color = ant.get_caste_color()
        radius = 3 if ant.caste == AntCaste.NURSE else 4
        pygame.draw.circle(screen, color, center, radius)
        if ant.carrying_food:
            pygame.draw.circle(screen, (40, 170, 60), (center[0], center[1] - 6), 3)


def _draw_room_labels(screen: pygame.Surface, colony: Colony, font: pygame.font.Font) -> None:
    labels = (
        ("garden", "Garden"),
        ("brood", "Brood"),
        ("dump", "Dump"),
    )
    for kind, text in labels:
        room = colony.nest.chamber(kind)
        label = font.render(text, True, (70, 48, 32))
        anchor = nest_to_screen(room.center[0], room.bounds[1] + 12)
        rect = label.get_rect(center=anchor)
        screen.blit(label, rect)
