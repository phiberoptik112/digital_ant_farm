"""Colony behavior parameters: the knobs both the queen panel and the director turn."""
import math
from dataclasses import dataclass
from typing import Dict, Mapping


@dataclass(frozen=True)
class ParamSpec:
    name: str
    label: str
    min_val: float
    max_val: float
    step: float
    default: float
    description: str

    def clamp(self, value: float) -> float:
        return max(self.min_val, min(self.max_val, float(value)))


PARAM_SPECS = (
    ParamSpec('diffusion_rate', 'Diffusion D', 0.0, 40.0, 0.5, 4.0,
              'How fast pheromone spreads sideways (px^2/s). High = wide, blurry trails.'),
    ParamSpec('home_trail_strength', 'Home q /px', 0.05, 3.0, 0.05, 0.4,
              'Home pheromone laid per pixel by searching ants. Marks explored ground.'),
    ParamSpec('food_trail_strength', 'Food q /px', 0.05, 5.0, 0.05, 1.0,
              'Food pheromone laid per pixel by returning/trail ants. Recruits foragers.'),
    ParamSpec('home_trail_decay', 'Home lambda 1/s', 0.01, 0.20, 0.005, math.log(2.0) / 15.0,
              'Evaporation rate of home pheromone. High = searchers revisit ground sooner.'),
    ParamSpec('food_trail_decay', 'Food lambda 1/s', 0.01, 0.20, 0.005, math.log(2.0) / 20.0,
              'Evaporation rate of food pheromone. High = trails to exhausted food fade faster.'),
    ParamSpec('home_trail_radius', 'Home sense px', 4.0, 40.0, 1.0, 8.0,
              'Lateral antenna offset when sensing home pheromone.'),
    ParamSpec('food_trail_radius', 'Food sense px', 4.0, 40.0, 1.0, 8.0,
              'Lateral antenna offset when sensing food pheromone.'),
    ParamSpec('ant_max_velocity', 'Ant Max Velocity', 0.5, 5.0, 0.1, 2.0,
              'Top surface speed (px/frame).'),
    ParamSpec('ant_acceleration', 'Ant Acceleration', 0.1, 2.0, 0.1, 0.5,
              'Speed change per frame.'),
    ParamSpec('ant_turn_speed', 'Ant Turn Speed', 1.0, 10.0, 0.1, 3.0,
              'Max heading change per frame (degrees).'),
    ParamSpec('ant_detection_radius', 'Ant Detection Radius', 10.0, 50.0, 1.0, 20.0,
              'Radius within which a searching ant notices food.'),
    ParamSpec('food_sensing_range', 'Food look-ahead', 4.0, 48.0, 1.0, 16.0,
              'How far ahead ants probe the food trail.'),
    ParamSpec('home_sensing_range', 'Home look-ahead', 4.0, 48.0, 1.0, 16.0,
              'How far ahead ants probe the home field.'),
)

PARAM_SPECS_BY_NAME: Dict[str, ParamSpec] = {spec.name: spec for spec in PARAM_SPECS}


def default_params() -> Dict[str, float]:
    return {spec.name: spec.default for spec in PARAM_SPECS}


def clamp_params(params: Mapping[str, float]) -> Dict[str, float]:
    """Drop unknown names and clamp the rest into their slider range."""
    return {
        name: PARAM_SPECS_BY_NAME[name].clamp(value)
        for name, value in params.items()
        if name in PARAM_SPECS_BY_NAME
    }
