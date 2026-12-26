"""Takes the place of a recogniser that the server started itself, where only the questions to it count."""

from maximus_server.recognisers.beside import Door


class MadeUpBeside:
    """Counts what it is told."""

    def __init__(self):
        self.told = []
        self.door = None

    def at(self, url):
        """It listens there."""
        self.door = Door(int(url.partition("127.0.0.1:")[2].partition("/")[0]), "made up")
        return self

    async def ready(self):
        return self.door

    def holds(self, door, ours):
        return True

    def was_heard(self):
        self.told.append("heard")

    def was_stuck(self):
        self.told.append("stuck")

    def give_up(self, door):
        assert door == self.door
        self.told.append("given up")
