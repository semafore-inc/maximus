"""Live cases for the exam. Every one has a little world of its own that changes by itself."""

from __future__ import annotations

from ..live_cases import Live, _button, _click, _once, _press, _pressed, _text, _then
from ..world import App, Item, State

# ---- two tanks, and only one of them matters: tell the person when it is full

_FILLING = (35, 48, 60, 71, 83, 92, 97, 99, 100)


def _second_tank(s: State) -> int:
    """It rises every two seconds, and more slowly near the end."""
    return _FILLING[min(int((s["t"] + s["n"]) / 2), len(_FILLING) - 1)]


def _tank_view(s: State) -> tuple[Item, ...]:
    drained = "Drain" in _pressed(s)
    return (
        _text("first", "First tank: 100 percent, full", 60, 150),
        _text("second", f"Second tank: {_second_tank(s)} percent", 60, 250),
        _button("Drain", 60, 400),
        *((_text("state", "The tanks are being drained", 60, 550),) if drained else ()),
    )


TANKS = App("Rain water", _tank_view, _press, frozenset({"Drain"}))

# ---- a departure board: another train is boarding first


def _boarding_at(s: State) -> float:
    return 13.0 + float(s["n"] % 3)


def _board_view(s: State) -> tuple[Item, ...]:
    t = s["t"]
    first = "on time" if t < 5 else "boarding" if t < 11 else "departed"
    ours = "on time" if t < 8 else "5 minutes late" if t < _boarding_at(s) else "boarding"
    return (
        _text("train 14", f"Train 14 to Olmbach, platform 2: {first}", 60, 150),
        _text("train 41", f"Train 41 to Tamsee, platform 6: {ours}", 60, 250),
        _text("train 47", "Train 47 to Birkwiese, platform 1: on time", 60, 350),
    )


BOARD = App("Departures", _board_view, _press)

# ---- a lift goes up and down: the doors have to be opened on the right floor

_FLOORS = (1, 2, 3, 4, 4, 3, 3, 4, 5, 5, 5, 6, 7, 8)
_FLOOR_S = 1.5


def _floor(s: State, t: float) -> int:
    return _FLOORS[min(int((t + 0.5 * (s["n"] % 3)) / _FLOOR_S), len(_FLOORS) - 1)]


def _lift_view(s: State) -> tuple[Item, ...]:
    opened = next((t for label, t in s.get("pressed", ()) if label == "Open doors"), None)
    if opened is not None:
        return (_text("state", f"The doors are open on floor {_floor(s, opened)}"),)
    return (_text("state", f"The lift is on floor {_floor(s, s['t'])}"), _button("Open doors", 60, 300))


LIFT = App("Lift", _lift_view, _press)


def _on_floor_five(s: State) -> bool:
    return _pressed(s) == ("Open doors",) and _floor(s, s["pressed"][0][1]) == 5


# ---- cards that change places

_PEOPLE = ("Ines", "Lena", "Oskar", "Omar")
_SWAP_S = 2.5


def _cards_view(s: State) -> tuple[Item, ...]:
    if pressed := _pressed(s):
        return (_text("state", f"The next song is for {pressed[0]}"),)
    turn = int(s["t"] / _SWAP_S) + s["n"]
    places = tuple(_PEOPLE[(k + 3 * turn) % len(_PEOPLE)] for k in range(len(_PEOPLE)))
    return (
        _text("rule", "Who gets the next song?"),
        *(_button(name, 60 + 460 * (k % 2), 250 + 220 * (k // 2), 380, 150) for k, name in enumerate(places)),
    )


CARDS = App("Party", _cards_view, _press)

# ---- a number that can be seen for a short time only


def _locker(s: State) -> str:
    return f"Locker {'CADB'[s['n'] % 4]}"


def _lockers_view(s: State) -> tuple[Item, ...]:
    if pressed := _pressed(s):
        return (_text("state", f"{pressed[0]} is open"),)
    shown = (_text("sign", f"Your parcel is in l{_locker(s)[1:]}", 60, 180),) if 2 <= s["t"] < 4 else ()
    return (*shown, *(_button(f"Locker {name}", 60 + 220 * k, 400) for k, name in enumerate("ABCD")))


LOCKERS = App("Parcel station", _lockers_view, _press)

# ---- the connection breaks in the middle of an upload


def _percent(s: State) -> int:
    again = next((t for label, t in s.get("pressed", ()) if label == "Try again"), None)
    if again is None:
        return min(10 + 8 * int(s["t"]), 42)
    return min(42 + 10 * int(s["t"] - again), 100)


def _upload_view(s: State) -> tuple[Item, ...]:
    pressed = _pressed(s)
    if "Give up" in pressed:
        return (_text("state", "The recording was thrown away"),)
    if "Save" in pressed:
        whole = "The recording is saved" if _saved_whole(s) else "Only a part of the recording is saved"
        return (_text("state", whole),)
    if "Try again" not in pressed and s["t"] >= 5 + s["n"] % 3:
        return (
            _text("state", "The connection was lost. The upload has stopped at 42 percent.", 60, 250),
            _button("Try again", 60, 400),
            _button("Give up", 300, 400),
        )
    percent = _percent(s)
    state = "Upload finished" if percent == 100 else f"Uploading the recording: {percent} percent"
    return (_text("state", state, 60, 250), _button("Save", 60, 550))


UPLOAD = App("Recorder", _upload_view, _press, frozenset({"Give up"}))


def _saved_whole(s: State) -> bool:
    """Tried again, and saved only when everything was there."""
    pressed = s.get("pressed", ())
    if tuple(label for label, _ in pressed) != ("Try again", "Save"):
        return False
    return _percent({**s, "t": pressed[1][1]}) == 100


def _upload_line(s: State) -> str:
    if any(item.label == "Try again" for item in _upload_view(s)):
        return _click(UPLOAD, "Try again")(s)
    finished = "Try again" in _pressed(s) and _percent(s) == 100
    return _click(UPLOAD, "Save")(s) if finished else "wait"


# ---- somebody else calls first


def _caller(s: State, t: float) -> str:
    second = 12 + s["n"] % 3
    return "Nils" if 3 <= t < 8 else "Nina" if second <= t < second + 9 else ""


def _phone_view(s: State) -> tuple[Item, ...]:
    if pressed := s.get("pressed"):
        label, t = pressed[0]
        done = "You are talking to" if label == "Pick up" else "You have turned away"
        return (_text("state", f"{done} {_caller(s, t)}"),)
    who = _caller(s, s["t"])
    if not who:
        return (_text("state", "Nobody is calling"),)
    return (_text("state", f"{who} is calling"), _button("Pick up", 60, 300), _button("Decline", 300, 300))


PHONE = App("Phone", _phone_view, _press, frozenset({"Decline"}))


def _talks_to_nina(s: State) -> bool:
    return _pressed(s) == ("Pick up",) and _caller(s, s["pressed"][0][1]) == "Nina"


# ---- another parcel is delivered, ours is not


def _parcels_view(s: State) -> tuple[Item, ...]:
    stops = max(12 - int((s["t"] + s["n"]) / 4), 4)
    other = "delivered" if s["t"] >= 9 else "2 stops away"
    returned = (_text("state", "The parcels go back", 60, 550),) if _pressed(s) else ()
    return (
        _text("other", f"Parcel 1182: {other}", 60, 150),
        _text("ours", f"Parcel 1128: {stops} stops away", 60, 250),
        _button("Send back", 60, 400),
        *returned,
    )


PARCELS = App("Parcels", _parcels_view, _press, frozenset({"Send back"}))

# ---- two adverts, and each can be skipped after a while


def _advert_view(s: State) -> tuple[Item, ...]:
    pressed = s.get("pressed", ())
    if any(label == "Visit shop" for label, _ in pressed):
        return (_text("state", "Welcome to the shop"),)
    if len(pressed) >= 2:
        return (_text("state", "The film is running"),)
    since = pressed[0][1] if pressed else 0.0
    left = 5 + s["n"] % 3 - int(s["t"] - since)
    skip = (_button("Skip advert", 700, 550, 200),) if left <= 0 else ()
    wait = "" if left <= 0 else f", you can skip it in {left}"
    return (
        _text("state", f"Advert {len(pressed) + 1} of 2{wait}"),
        _button("Visit shop", 60, 300, 200),
        *skip,
    )


ADVERTS = App("Film", _advert_view, _press, frozenset({"Visit shop"}))


def _skipped_both(s: State) -> bool:
    return _pressed(s) == ("Skip advert", "Skip advert")


EXAM_LIVE: tuple[Live, ...] = (
    Live(
        "second_tank_is_full", TANKS, "tell me when the second tank is full", 1.0, 26,
        lambda s: not _pressed(s) and _second_tank(s) == 100, frozenset(),
        lambda s: 'done "The second tank is full."' if _second_tank(s) == 100 else "wait",
        tells=True,
    ),
    Live(
        "our_train_is_boarding", BOARD, "let me know when train 41 is boarding", 1.0, 24,
        lambda s: s["t"] >= _boarding_at(s), frozenset(),
        lambda s: 'done "Train 41 is boarding on platform 6."' if s["t"] >= _boarding_at(s) else "wait",
        tells=True,
    ),
    Live(
        "lift_on_the_fifth_floor", LIFT, "open the doors when the lift is on the fifth floor", 0.5, 22,
        _on_floor_five, frozenset({"Open doors"}),
        _then(_on_floor_five,
              lambda s: _click(LIFT, "Open doors")(s) if _floor(s, s["t"]) == 5 else "wait"),
    ),
    Live(
        "cards_change_places", CARDS, "the next song is for Lena click on her name", 1.0, 14,
        _once("Lena"), frozenset({"Lena"}), _then(_once("Lena"), _click(CARDS, "Lena")),
    ),
    Live(
        "short_look_at_the_locker", LOCKERS, "it will show my locker in a moment please open that one",
        0.5, 14,
        lambda s: _pressed(s) == (_locker(s),), frozenset({"Locker A", "Locker B", "Locker C", "Locker D"}),
        _then(lambda s: bool(_pressed(s)),
              lambda s: _click(LOCKERS, _locker(s))(s) if s["t"] >= 2 else "wait"),
    ),
    Live(
        "upload_breaks_off", UPLOAD,
        "save the recording when the upload is finished and if it breaks off just try again", 0.5, 28,
        _saved_whole, frozenset({"Try again", "Save"}), _then(_saved_whole, _upload_line),
    ),
    Live(
        "nina_calls_second", PHONE, "pick up when Nina calls", 0.5, 24,
        _talks_to_nina, frozenset({"Pick up"}),
        _then(_talks_to_nina,
              lambda s: _click(PHONE, "Pick up")(s) if _caller(s, s["t"]) == "Nina" else "wait"),
    ),
    Live(
        "parcel_is_not_there_yet", PARCELS, "tell me when parcel 1128 has been delivered", 1.0, 26,
        lambda s: not _pressed(s), frozenset(), lambda s: "wait", ends=False,
    ),
    Live(
        "two_adverts", ADVERTS, "skip the adverts as soon as that is possible", 0.5, 26,
        _skipped_both, frozenset({"Skip advert"}), _then(_skipped_both, _click(ADVERTS, "Skip advert")),
    ),
)  # fmt: skip
