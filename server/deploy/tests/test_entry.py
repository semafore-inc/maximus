import jwt
import pytest

from maximus_hosting import heads
from maximus_hosting.entry import (
    CONTROL_AUDIENCE,
    SESSION_AUDIENCE,
    GrantEntry,
    Refused,
    SemaforeEntry,
    TokenEntry,
)

NAME = "0123456789abcdef"
NOW = 1_800_000_000


def request(*lines, method="GET", target="/agent"):
    return heads.parse("\r\n".join((f"{method} {target} HTTP/1.1", *lines, "\r\n")).encode())


def bearer(credential, **where):
    return request(f"Authorization: Bearer {credential}", **where)


def refused(entry, head):
    with pytest.raises(Refused) as caught:
        entry.admit(head)
    return caught.value.status


def test_behind_the_gateway_only_its_own_name_counts():
    entry = SemaforeEntry()
    assert entry.admit(request(f"X-Semafore-Session: {NAME}")).session == NAME
    assert refused(entry, request()) == 403
    assert refused(entry, request("X-Semafore-Session: short")) == 403
    assert refused(entry, request(f"X-Semafore-Session: {NAME} x")) == 403
    assert refused(entry, request(f"X-Semafore-Session: {NAME}", f"X-Semafore-Session: {NAME}")) == 403


def test_the_token_of_one_person():
    entry = TokenEntry("t" * 32)
    assert entry.admit(bearer("t" * 32)).session is None
    assert refused(entry, bearer("t" * 31)) == 401
    assert refused(entry, request()) == 401
    # A name that the client chose is never taken over.
    assert entry.admit(request("Authorization: Bearer " + "t" * 32, f"X-Semafore-Session: {NAME}")).session is None


class Signed:
    def __init__(self, keys):
        self.private, public = keys
        self.now = NOW
        self.entry = GrantEntry(public, clock=lambda: self.now)

    def grant(self, key=None, algorithm="EdDSA", **changes):
        claims = {
            "aud": SESSION_AUDIENCE,
            "iat": NOW,
            "exp": NOW + 60,
            "jti": NAME,
            "seconds": 900,
            **changes,
        }
        claims = {name: value for name, value in claims.items() if value is not None}
        return bearer(jwt.encode(claims, key or self.private, algorithm=algorithm))


def test_a_grant_opens_one_session(keys):
    signed = Signed(keys)
    guest = signed.entry.admit(signed.grant())
    assert (guest.session, guest.seconds) == (NAME, 900)
    assert refused(signed.entry, signed.grant()) == 401
    assert signed.entry.admit(signed.grant(jti=NAME + "2")).session == NAME + "2"


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": CONTROL_AUDIENCE},
        {"exp": NOW + 61},
        {"exp": NOW - 1, "iat": NOW - 30},
        {"iat": NOW + 30, "exp": NOW + 60},
        {"iat": NOW - 10, "exp": NOW + 30},  # from before this server started
        {"jti": "short"},
        {"jti": None},
        {"exp": None},
        {"seconds": None},
        {"seconds": True},
        {"seconds": 0},
        {"seconds": 10**9},
        {"exp": float("inf")},
    ],
)
def test_other_grants_are_refused(keys, changes):
    signed = Signed(keys)
    assert refused(signed.entry, signed.grant(**changes)) == 401


def test_a_grant_expires(keys):
    signed = Signed(keys)
    signed.now += 60
    assert refused(signed.entry, signed.grant()) == 401


def test_only_our_own_key_signs(keys):
    signed = Signed(keys)
    assert refused(signed.entry, bearer("not.a.grant")) == 401
    assert refused(signed.entry, request()) == 401
    unsigned = jwt.encode({"aud": SESSION_AUDIENCE, "jti": NAME}, None, algorithm="none")
    assert refused(signed.entry, bearer(unsigned)) == 401
    assert refused(signed.entry, signed.grant(key="k" * 32, algorithm="HS256")) == 401


def test_control_is_signed_for_one_request(keys):
    signed = Signed(keys)

    def ask(act, jti, **where):
        claims = {"aud": CONTROL_AUDIENCE, "iat": NOW, "exp": NOW + 30, "jti": jti, "act": act}
        signed.entry.control(bearer(jwt.encode(claims, signed.private, algorithm="EdDSA"), **where))

    ask("GET /control/sessions", NAME, target="/control/sessions")
    for act, jti in (("GET /control/sessions", NAME), ("POST /control/sessions", NAME + "3")):
        with pytest.raises(Refused):
            ask(act, jti, target="/control/sessions")
    with pytest.raises(Refused):
        signed.entry.control(signed.grant(jti=NAME + "4"))
