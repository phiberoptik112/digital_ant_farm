"""Which playfield camera is showing. Toggling it does not move the simulation."""


class PlayfieldCamera:
    def __init__(self) -> None:
        self.show_colony = False

    def toggle(self) -> None:
        self.show_colony = not self.show_colony
