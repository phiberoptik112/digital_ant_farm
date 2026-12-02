import pygame
import numpy as np
import time
from entities.ant import Ant, AntState, AntCaste, Locus
from entities.pheromone import PheromoneManager, PheromoneType
from entities.food import FoodManager
from entities.colony import Colony
from queen_controls import QueenControls
from ui_controls import FoodSystemUI
from views.camera import PlayfieldCamera
from views.colony_view import draw_colony_cutaway, draw_surface_mound
from mind.config import load_config
from mind.control_server import ControlServer
from mind.director import ColonyDirector
from mind.observation import build_observation

pygame.init()

# Screen setup
SCREEN_WIDTH = 1200
SCREEN_HEIGHT = 800
screen = pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
pygame.display.set_caption('Digital Ant Farm - Enhanced Colony & Pheromone System')
clock = pygame.time.Clock()
running = True

# Colors
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)
BROWN = (139, 69, 19)

# --- Simulation Setup ---
pheromone_manager = PheromoneManager(world_bounds=(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT))
food_manager = FoodManager(world_bounds=(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT))

# Create a colony at the center
colony = Colony(position=(400, 300), max_population=50, spawn_rate=0.05)
colony.set_pheromone_manager(pheromone_manager)
colony.set_world_bounds((0, 0, SCREEN_WIDTH, SCREEN_HEIGHT))
colony.receive_food(100.0)

# Create queen controls UI
queen_controls = QueenControls(x=850, y=50, width=350, height=660)

# Nest location (for compatibility with existing ant logic)
nest_pos = colony.position
nest_radius = 30

# Forage patches: a few clumps on open ground, off the queen panel and away from the nest.
food_manager.generate_patches(colony.position)

# Font for information display
font = pygame.font.Font(None, 24)
font_large = pygame.font.Font(None, 36)

# Time tracking for delta time calculation
last_time = time.time()
camera = PlayfieldCamera()

# --- Colony director (LLM, human in the loop) ---
director = ColonyDirector(load_config())
sim_time = 0.0
latest_observation = None


def observe_colony():
    global latest_observation
    latest_observation = build_observation(
        colony, food_manager, pheromone_manager, queen_controls.get_behavior_params(), sim_time)
    return latest_observation


try:
    control_server = ControlServer(director, port=director.config.control_port,
                                   latest_observation=lambda: latest_observation).start()
    print(f"Colony director control API: http://127.0.0.1:{control_server.address[1]}/")
except OSError as exc:
    control_server = None
    print(f"Colony director control API disabled: {exc}")


def draw_director_hud(target):
    status = director.status()
    line = f"Mind [{status['mode'].upper()}] {status['backend']}:{status['model']}"
    if status['in_flight']:
        line += "  thinking..."
    if status['last_error']:
        line += f"  error: {status['last_error'][:70]}"
    lines = [(line, (180, 200, 255))]
    pending = status['pending']
    if pending:
        lines.append((f"#{pending['id']} proposes: {pending['summary'][:110]}  [Y]es / [N]o", (255, 230, 140)))
        lines.append((pending['rationale'][:130], (200, 200, 200)))
    lines.append(("L - cycle mind mode   D - decide now", (140, 140, 140)))
    y = SCREEN_HEIGHT - 10 - 20 * len(lines)
    for text, color in lines:
        target.blit(font.render(text, True, color), (10, y))
        y += 20


def blit_pheromone_field(target, manager):
    """Draw the concentration grids. Alpha tracks C and reaches 0."""
    rgba = np.ascontiguousarray(manager.rasterize())
    height, width = rgba.shape[:2]
    if width == 0 or height == 0:
        return
    # surfarray rejects a 4-channel grid. frombuffer keeps the alpha channel,
    # and copy() detaches the surface from the numpy buffer.
    field_surface = pygame.image.frombuffer(rgba, (width, height), "RGBA").copy()
    scaled = pygame.transform.scale(field_surface, (SCREEN_WIDTH, SCREEN_HEIGHT))
    target.blit(scaled, (0, 0))


def draw_surface(target, food, pheromones, nest_colony):
    """Top-down foraging map. Ants inside the nest are not drawn here."""
    drawn_patches = set()
    for food_source in food._food_sources:
        patch_id = food_source.patch_id
        if patch_id is not None and patch_id not in drawn_patches:
            drawn_patches.add(patch_id)
            center = food.active_patch_center(patch_id)
            if center is not None:
                marker_radius = int(round(2.5 * food.patch_sigma))
                pygame.draw.circle(
                    target, (86, 122, 70),
                    (int(center[0]), int(center[1])),
                    marker_radius, 1,
                )
        if food_source.visual_radius > 0:
            x, y = int(food_source.position[0]), int(food_source.position[1])
            radius = int(food_source.visual_radius)
            color = food_source.visual_color
            alpha = max(50, min(255, int(255 * food_source.amount / food_source.max_amount)))
            food_surface = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
            pygame.draw.circle(food_surface, (*color, alpha), (radius, radius), radius)
            target.blit(food_surface, (x - radius, y - radius))
            border_color = (255, 255, 255) if food_source.is_available else (100, 100, 100)
            pygame.draw.circle(target, border_color, (x, y), radius, 2)
            if food_source.expires and food_source.is_available:
                time_left = food_source.time_until_expiration
                if time_left < 10:
                    timer_text = font.render(f"{time_left:.1f}s", True, (255, 200, 200))
                    text_rect = timer_text.get_rect(center=(x, y - radius - 15))
                    target.blit(timer_text, text_rect)
            elif food_source.expires:
                refresh_time = food_source.time_until_refresh
                if refresh_time > 0:
                    timer_text = font.render(f"R:{refresh_time:.1f}s", True, (200, 200, 255))
                    text_rect = timer_text.get_rect(center=(x, y - radius - 15))
                    target.blit(timer_text, text_rect)

    blit_pheromone_field(target, pheromones)
    draw_surface_mound(target, nest_colony)

    for ant in nest_colony.get_ants():
        if ant.locus != Locus.SURFACE:
            continue
        x, y = int(ant.position[0]), int(ant.position[1])
        ant_color = ant.get_caste_color()
        pygame.draw.circle(target, ant_color, (x, y), 5)
        rad = np.deg2rad(ant.orientation)
        end_x = int(x + 10 * np.cos(rad))
        end_y = int(y + 10 * np.sin(rad))
        darker_color = tuple(max(0, c - 50) for c in ant_color)
        pygame.draw.line(target, darker_color, (x, y), (end_x, end_y), 2)

# --- Main Loop ---
while running:
    # Calculate delta time
    current_time = time.time()
    delta_time = current_time - last_time
    last_time = current_time

    # Handle events
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                running = False
            elif event.key == pygame.K_SPACE:
                # Reset simulation (reset ants to nest, clear pheromones)
                pheromone_manager.clear_all()
                colony.reset_ants_to_nest()
            elif event.key == pygame.K_TAB:
                # Toggle between queen controls and food controls
                pass  # TODO: Implement toggle between UI modes
            elif event.key == pygame.K_r:
                food_manager.generate_patches(colony.position)
            elif event.key == pygame.K_c:
                food_manager.clear_all_food()
            elif event.key == pygame.K_v:
                camera.toggle()
            elif event.key == pygame.K_l:
                print(f"Colony director mode: {director.cycle_mode().value}")
            elif event.key == pygame.K_d:
                director.request_now()
            elif event.key in (pygame.K_y, pygame.K_n) and director.pending() is not None:
                if event.key == pygame.K_y:
                    director.approve(note='approved in game')
                else:
                    director.reject(note='rejected in game')
        elif event.type == pygame.MOUSEBUTTONDOWN:
            # Check if click is outside UI areas - reset sliders if so
            mouse_pos = pygame.mouse.get_pos()
            queen_controls_rect = pygame.Rect(queen_controls.x, queen_controls.y, queen_controls.width, queen_controls.height)
            
            if not queen_controls_rect.collidepoint(mouse_pos):
                # Click outside queen controls - reset all sliders
                queen_controls.reset_all_sliders()
            
            # Handle queen controls events
            queen_controls.handle_event(event, colony)
        else:
            # Handle queen controls events for other event types
            queen_controls.handle_event(event, colony)

    # Clear screen
    screen.fill((30, 30, 30))

    # Update systems. Pheromones integrate after this frame's deposits.
    food_manager.update_all(delta_time)
    colony.update()
    sim_time += delta_time
    director.tick(sim_time, observe_colony)
    director.apply_ready(queen_controls, colony)

    # Get behavior parameters from queen controls
    behavior_params = queen_controls.get_behavior_params()
    pheromone_manager.apply_behavior_params(behavior_params)
    food_q = behavior_params['food_trail_strength']
    home_q = behavior_params['home_trail_strength']
    
    # --- Ant update and interaction logic ---
    for ant in colony.get_ants():
        if ant.locus != Locus.SURFACE:
            continue
        # Apply behavior parameters to ant
        ant._max_velocity = behavior_params['ant_max_velocity']
        ant._acceleration = behavior_params['ant_acceleration']
        ant._turn_speed = behavior_params['ant_turn_speed']
        ant._detection_radius = behavior_params['ant_detection_radius']
        ant._food_sensing_range = behavior_params['food_sensing_range']
        ant._home_sensing_range = behavior_params['home_sensing_range']
        ant._food_sense_offset = behavior_params['food_trail_radius']
        ant._home_sense_offset = behavior_params['home_trail_radius']
        ant.set_nest_position(colony.position)
        previous_position = ant.position

        # Check for food collision (forage patches)
        if ant.state == AntState.SEARCHING and not ant.carrying_food:
            nearby_food = food_manager.get_food_in_range(ant.position, ant._detection_radius)
            if nearby_food:
                closest_food = min(nearby_food, key=lambda f: f.distance_to(ant.position))
                if closest_food.distance_to(ant.position) < 15:
                    collected = closest_food.collect_food(5.0)
                    if collected > 0:
                        ant.set_carrying_food(True)
                        ant.set_state(AntState.RETURNING)
                        ant._food_amount = collected
                        ant._home_position = colony.position
                else:
                    dx = closest_food.position[0] - ant.position[0]
                    dy = closest_food.position[1] - ant.position[1]
                    distance = np.sqrt(dx*dx + dy*dy)
                    if distance > 0:
                        target_angle = np.rad2deg(np.arctan2(dy, dx))
                        ant.orientation = target_angle

        # The mound is an entrance. Food is unloaded in the garden, not here.
        if ant.state == AntState.RETURNING and colony.try_enter(ant):
            continue

        # Move, then secrete along the segment that was just traveled.
        # Searching ants lay home pheromone continuously. Returning ants and
        # ants already on a food trail lay food pheromone, so traffic reinforces it.
        if ant.state == AntState.RETURNING:
            nest_dir = (colony.position[0] - ant.position[0], colony.position[1] - ant.position[1])
            nest_dist = np.sqrt(nest_dir[0]**2 + nest_dir[1]**2)
            if nest_dist > 0:
                nest_angle = np.rad2deg(np.arctan2(nest_dir[1], nest_dir[0]))
                ant.turn_towards(nest_angle)
                ant.accelerate(ant._max_velocity)
                ant.move(ant._velocity)
            ant.deposit_along_path(previous_position, ant.position, PheromoneType.FOOD_TRAIL, food_q)
        elif ant.state == AntState.FOLLOWING_TRAIL:
            ant.step()
            ant.deposit_along_path(previous_position, ant.position, PheromoneType.FOOD_TRAIL, food_q)
        elif ant.state == AntState.SEARCHING:
            ant.step()
            if ant.state == AntState.FOLLOWING_TRAIL:
                ant.deposit_along_path(previous_position, ant.position, PheromoneType.FOOD_TRAIL, food_q)
            else:
                ant.deposit_along_path(previous_position, ant.position, PheromoneType.HOME_TRAIL, home_q)
        else:
            ant.step()

    for ant in colony.get_ants():
        if ant.locus == Locus.NEST:
            colony.step_nest_ant(ant, delta_time)

    pheromone_manager.update_all(delta_time)

    # --- Rendering ---

    if camera.show_colony:
        draw_colony_cutaway(screen, colony, font)
    else:
        draw_surface(screen, food_manager, pheromone_manager, colony)

    # Display colony statistics
    stats = colony.get_statistics()
    pheromone_stats = pheromone_manager.get_statistics()
    text_lines = [
        f"Population: {stats['population']}/{stats['max_population']}",
        f"Food: {stats['food_storage']:.1f}/{stats['max_food_storage']:.1f}",
        f"Level: {stats['development_level']}",
        f"Total Food: {stats['total_food_collected']:.1f}",
        "",
        "Ant Populations:",
        f"Workers: {stats['caste_populations'].get(AntCaste.WORKER, 0)}",
        f"Soldiers: {stats['caste_populations'].get(AntCaste.SOLDIER, 0)}",
        f"Scouts: {stats['caste_populations'].get(AntCaste.SCOUT, 0)}",
        f"Nurses: {stats['caste_populations'].get(AntCaste.NURSE, 0)}",
        "",
        f"Food Sources: {len(food_manager._food_sources)}",
        f"Pheromone mass: {pheromone_stats['total_strength']:.1f}",
        f"Active cells: {pheromone_stats['total_pheromones']}",
        f"FPS: {clock.get_fps():.1f}"
    ]
    
    # Calculate statistics display area
    stats_y_start = 10
    stats_line_height = 22  # Reduced line height for better spacing
    
    for i, line in enumerate(text_lines):
        if line:  # Skip empty lines
            text_surface = font.render(line, True, (255, 255, 255))
            screen.blit(text_surface, (10, stats_y_start + i * stats_line_height))

    # Draw the queen controls UI
    queen_controls.draw(screen, colony)
    draw_director_hud(screen)

    # Draw instructions with proper spacing
    instructions = [
        "SPACE - Reset Simulation",
        "R - Regenerate Food",
        "C - Clear All Food",
        "V - Colony view",
        "L / D / Y / N - Colony mind",
        "ESC - Exit",
        "Watch the green pheromone trails!"
    ]
    
    # Calculate instructions position to avoid overlap with statistics
    # Statistics end at approximately: stats_y_start + len(text_lines) * stats_line_height
    stats_end_y = stats_y_start + len(text_lines) * stats_line_height
    instructions_y_start = stats_end_y + 40  # Add 40px buffer
    
    for i, instruction in enumerate(instructions):
        text = font.render(instruction, True, (200, 200, 200))
        screen.blit(text, (10, instructions_y_start + i * 22))

    pygame.display.flip()
    clock.tick(60)

pygame.quit()

