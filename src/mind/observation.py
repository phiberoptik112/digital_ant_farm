"""Compact, JSON-safe snapshot of colony state for the director. Built on the main thread."""
import math
from typing import Any, Dict, Mapping

from entities.ant import AntCaste, AntState, Locus
from mind.params import PARAM_SPECS

CASTE_COSTS = {AntCaste.WORKER: 10.0, AntCaste.SOLDIER: 15.0, AntCaste.SCOUT: 12.0, AntCaste.NURSE: 8.0}
CASTE_ROLES = {
    AntCaste.WORKER: 'balanced forager',
    AntCaste.SOLDIER: 'slow, wide detection',
    AntCaste.SCOUT: 'fast explorer, wide detection',
    AntCaste.NURSE: 'cheap, slow, short detection',
}
MAX_FOOD_SOURCES = 6


def _round(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def build_observation(colony, food_manager, pheromone_manager,
                      params: Mapping[str, float], sim_time: float) -> Dict[str, Any]:
    stats = colony.get_statistics()
    nest_x, nest_y = colony.position

    states = {state.name: 0 for state in AntState}
    on_surface = 0
    carrying = 0
    for ant in colony.get_ants():
        if ant.locus == Locus.SURFACE:
            on_surface += 1
            states[ant.state.name] += 1
        if ant.carrying_food:
            carrying += 1

    sources = []
    for source in food_manager._food_sources:
        if not source.is_available:
            continue
        sx, sy = source.position
        sources.append({
            'distance_from_nest': _round(math.hypot(sx - nest_x, sy - nest_y), 0),
            'amount': _round(source.amount, 1),
            'max_amount': _round(source.max_amount, 1),
        })
    sources.sort(key=lambda s: s['distance_from_nest'])

    food_stats = food_manager.get_statistics()
    pheromone_stats = pheromone_manager.get_statistics()

    return {
        'sim_time_s': _round(sim_time, 1),
        'colony': {
            'population': stats['population'],
            'max_population': stats['max_population'],
            'food_storage': _round(stats['food_storage'], 1),
            'max_food_storage': _round(stats['max_food_storage'], 1),
            'development_level': stats['development_level'],
            'total_food_collected': _round(stats['total_food_collected'], 1),
            'total_ants_died': stats['total_ants_died'],
            'eggs': stats['eggs'],
            'pupae': stats['pupae'],
            'castes': {caste.name: count for caste, count in stats['caste_populations'].items()},
        },
        'ants': {
            'on_surface': on_surface,
            'in_nest': stats['population'] - on_surface,
            'carrying_food': carrying,
            'surface_states': states,
        },
        'food': {
            'available_sources': food_stats['available_sources'],
            'total_food_in_world': _round(food_stats['total_food'], 1),
            'nearest_sources': sources[:MAX_FOOD_SOURCES],
        },
        'pheromones': {
            'occupied_cells': pheromone_stats['total_pheromones'],
            'cells_by_type': pheromone_stats['type_counts'],
            'total_mass': _round(pheromone_stats['total_strength'], 1),
        },
        'parameters': {
            spec.name: {
                'value': _round(params.get(spec.name, spec.default), 4),
                'min': spec.min_val,
                'max': spec.max_val,
                'meaning': spec.description,
            }
            for spec in PARAM_SPECS
        },
        'castes': {
            caste.name: {'food_cost': CASTE_COSTS[caste], 'role': CASTE_ROLES[caste]}
            for caste in AntCaste
        },
    }
