#!/usr/bin/env python3
"""Headless tests for the founding nest cutaway. No window."""

import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), "src"))

from entities.ant import Ant, AntCaste, AntState, Locus, NestGoal
from entities.colony import Colony
from entities.nest import Nest
from views.camera import PlayfieldCamera


def test_open_and_soil():
    nest = Nest.founding()
    assert nest.contains(110, 160)
    assert nest.chamber_at(110, 160) == "garden"
    assert nest.contains(178, 160)  # join from garden to shaft
    assert not nest.contains(150, 100)
    print("✓ Open rooms and soil passed")


def test_entrance_does_not_unload():
    colony = Colony(position=(400, 300))
    ant = Ant(position=(400, 300), caste=AntCaste.WORKER)
    ant.set_state(AntState.RETURNING)
    ant.set_carrying_food(True)
    ant._food_amount = 5.0
    before = colony.food_storage
    assert colony.try_enter(ant)
    assert ant.locus == Locus.NEST
    assert colony.nest.chamber_at(ant.nest_u, ant.nest_d) == "mouth"
    assert ant.carrying_food
    assert colony.food_storage == before
    print("✓ Entrance keeps the load passed")


def _walk(colony, ant, limit=400):
    for _ in range(limit):
        colony.step_nest_ant(ant, 0.1)
        yield ant


def test_delivery_once_in_the_garden():
    colony = Colony(position=(400, 300))
    ant = Ant(position=(400, 300), caste=AntCaste.WORKER)
    ant.set_state(AntState.RETURNING)
    ant.set_carrying_food(True)
    ant._food_amount = 5.0
    colony.try_enter(ant)
    before = colony.food_storage
    reached = False
    for _ in _walk(colony, ant):
        if colony.nest.chamber_at(ant.nest_u, ant.nest_d) == "garden":
            reached = True
            break
    assert reached, f"never reached the garden from {(ant.nest_u, ant.nest_d)}"
    assert colony.food_storage == before + 5.0
    assert not ant.carrying_food
    assert ant.nest_goal == NestGoal.MOUTH
    held = colony.food_storage
    for _ in range(30):
        colony.step_nest_ant(ant, 0.1)
    assert colony.food_storage == held
    print("✓ Garden delivery is once passed")


def test_unladen_forager_exits():
    colony = Colony(position=(400, 300))
    ant = Ant(position=(400, 300), caste=AntCaste.WORKER)
    ant.locus = Locus.NEST
    ant.nest_u = 200.0
    ant.nest_d = 160.0
    ant.nest_goal = NestGoal.MOUTH
    exited = False
    for _ in _walk(colony, ant):
        if ant.locus == Locus.SURFACE:
            exited = True
            break
    assert exited, f"still in the nest at {(ant.nest_u, ant.nest_d)}"
    assert ant.state == AntState.SEARCHING
    dx = ant.position[0] - colony.position[0]
    dy = ant.position[1] - colony.position[1]
    distance = (dx * dx + dy * dy) ** 0.5
    assert abs(distance - 24.0) < 0.01
    print("✓ Unladen exit passed")


def test_hatch_starts_in_brood():
    colony = Colony(position=(400, 300))
    colony._egg_duration = 0
    colony._pupa_duration = 0
    colony.update()
    adults = colony.get_ants()
    assert len(adults) == 1
    ant = adults[0]
    assert ant.locus == Locus.NEST
    assert colony.nest.chamber_at(ant.nest_u, ant.nest_d) == "brood"
    assert colony.queen_position == colony.nest.chamber("brood").center
    print("✓ Hatch and queen passed")


def test_egg_sits_in_brood():
    colony = Colony(position=(400, 300))
    assert colony.lay_egg(AntCaste.WORKER)
    egg = colony.eggs[-1]
    assert colony.nest.chamber_at(egg["u"], egg["d"]) == "brood"
    print("✓ Egg slot passed")


def test_camera_does_not_move_the_colony():
    colony = Colony(position=(400, 300))
    ant = Ant(position=(80, 80), caste=AntCaste.WORKER)
    ant.locus = Locus.SURFACE
    camera = PlayfieldCamera()
    food = colony.food_storage
    locus = ant.locus
    camera.toggle()
    assert camera.show_colony
    camera.toggle()
    assert not camera.show_colony
    assert colony.food_storage == food
    assert ant.locus == locus
    print("✓ Camera toggle passed")


def test_nurse_stays_in_the_garden():
    colony = Colony(position=(400, 300))
    ant = Ant(position=(400, 300), caste=AntCaste.NURSE)
    ant.set_state(AntState.RETURNING)
    ant.set_carrying_food(True)
    ant._food_amount = 5.0
    colony.try_enter(ant)
    reached = False
    for _ in _walk(colony, ant):
        if colony.nest.chamber_at(ant.nest_u, ant.nest_d) == "garden":
            reached = True
            break
    assert reached
    assert ant.nest_goal == NestGoal.GARDEN
    for _ in range(40):
        colony.step_nest_ant(ant, 0.1)
    assert ant.locus == Locus.NEST
    print("✓ Nurse stays passed")


if __name__ == "__main__":
    test_open_and_soil()
    test_entrance_does_not_unload()
    test_delivery_once_in_the_garden()
    test_unladen_forager_exits()
    test_hatch_starts_in_brood()
    test_egg_sits_in_brood()
    test_camera_does_not_move_the_colony()
    test_nurse_stays_in_the_garden()
    print("All nest tests passed")
