"""Takes the place of a recogniser that the server started itself, where only the questions to it count."""


class MadeUpBeside:
    """Counts what it is told."""

    def __init__(self):
        self.told = []

    async def ready(self):
        pass

    def holds(self, ours):
        return True

    def was_heard(self):
        self.told.append("heard")

    def was_stuck(self):
        self.told.append("stuck")
