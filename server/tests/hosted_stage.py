"""A hosted model on a virtual clock, with a made-up service behind it."""

from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.models.hosted import HostedModel, Service, Times
from maximus_server.models.openrouter import Rules
from maximus_server.spending import Limits, Spending
from maximus_server.testing.service import KEY, MODEL, PROVIDER, Inside

URL = "https://service.example/api/v1"
RULES = Rules(MODEL, (PROVIDER,), "minimal", think_tokens=4000)
TALK = (
    Conversation()
    .add("system", "rules")
    .add("user", "secret words", Picture(1, "image/png", b"secret picture"))
)


def hosted(
    service, *, day=5.0, session=5.0, key=KEY, reads_ahead=False, file=None, times=None, rules=RULES, **more
):
    spending = Spending(Limits(day, session), file)
    connection = Service(
        URL, key, rules, transport=Inside(service), times=times or Times(), counted_by=spending, **more
    )
    return HostedModel(connection, spending, reads_ahead=reads_ahead)


async def whole(model, talk=TALK, max_tokens=100):
    """The text and the end of an answer."""
    text, end = "", None
    async for piece in model.stream(talk, max_tokens=max_tokens):
        if isinstance(piece, End):
            end = piece
        else:
            text += piece
    return text, end
