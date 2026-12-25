"""The words that follow a "no", and quick answers about what stands before and after each of them."""

from __future__ import annotations


class Clause:
    """Words that are read one by one. A question about a group of words looks through all of them only once.

    Without that, the time for a long text would grow with its square, and everybody on the server would wait.
    """

    def __init__(self, text: str) -> None:
        self.words = tuple(text.split())
        self.bare = tuple(word.rstrip(",") for word in self.words)  #: without the comma after a word
        self._next: dict[tuple[frozenset[str], bool], tuple[int, ...]] = {}

    def __len__(self) -> int:
        return len(self.words)

    def next_place(self, group: frozenset[str], at: int, *, exact: bool = False) -> int:
        """Where the next of these words is, from this place on, or the number of words.

        A comma after it does not matter, unless it is to be ``exact``.
        """
        if (group, exact) not in self._next:
            found = [len(self.words)]
            words = self.words if exact else self.bare
            for place in range(len(words) - 1, -1, -1):
                found.append(place if words[place] in group else found[-1])
            self._next[group, exact] = tuple(reversed(found))
        return self._next[group, exact][at]

    def has_before(self, group: frozenset[str], at: int) -> bool:
        """Whether one of these words comes before this place."""
        return self.next_place(group, 0) < at

    def before(self, at: int, count: int) -> str:
        """The words just before this place, at most ``count`` of them, without commas."""
        return " ".join(self.bare[max(0, at - count) : at])
