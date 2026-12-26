"""The real sign-in service for the app's tests, with a made-up identity provider. Nothing leaves this computer.

Its argument is a JSON object: ``limits``, and ``server`` to start a real Maximus server as well: ``own``, or
``semafore`` for one behind the stand-in for Semafore's gateway. It writes JSON lines: its address, before that
the one of the gateway with a made-up key for it, then which
sessions it ended, and a ``problem`` if it cannot go on, such as a package that is missing. It reads JSON lines: ``open``
a session on the made-up platform, ``block`` somebody, or move the clock with ``later``. It ends when its input closes, so
it never outlives the test that started it.
"""

import asyncio
import contextlib
import json
import secrets
import sys
import tempfile
import time
from pathlib import Path

given = json.loads(sys.argv[1])
moved = 0.0


def tell(**what):
    print(json.dumps(what), flush=True)


try:
    import uvicorn
    from maximus_signin.keeper import Limits
    from maximus_signin.platforms import Grant, OwnServer, Seen, Semafore
    from maximus_signin.provider import Provider
    from maximus_signin.service import Service
    from maximus_signin.store import Store
    from rehearsal.identity import CLIENT, Identity
    from starlette.applications import Starlette

    if given.get("server"):
        # The copies import it in a program of their own.
        import maximus_hosting  # noqa: F401
        import maximus_server.app  # noqa: F401
except ImportError as error:
    tell(
        problem=f"{error}. MAXIMUS_SIGNIN_SOURCE has to be server/deploy of a checkout, with server/src beside it, and "
        "MAXIMUS_SERVER_PYTHON needs the packages of requirements-signin.lock and requirements.lock from there."
    )
    sys.exit(1)


def clock():
    return time.time() + moved


class MadeUp:
    """A platform where nothing runs. It tells the name of a session only once it is open."""

    def __init__(self):
        self.open = set()

    async def grant(self, seconds):
        return Grant("ws://127.0.0.1:9/agent", f"sg_{secrets.token_urlsafe(24)}", "soon", None)

    async def look(self):
        return Seen(frozenset(self.open))

    async def end(self, session):
        self.open.discard(session)
        tell(ended=session)

    async def close(self):
        pass


@contextlib.asynccontextmanager
async def web(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False, log_level="error"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    await serving


async def own_server(copies):
    """A real server that lets in whoever has a grant of this service."""
    from cryptography.hazmat.primitives import serialization as form
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(form.Encoding.PEM, form.PrivateFormat.PKCS8, form.NoEncryption()).decode()
    public = key.public_key().public_bytes(form.Encoding.PEM, form.PublicFormat.SubjectPublicKeyInfo).decode()
    copy = await copies.start(MAXIMUS_ENTRY="grants", MAXIMUS_GRANT_KEY=public)
    await copy.ready()
    return OwnServer(f"ws://127.0.0.1:{copy.port}/agent", private)


async def behind_the_gateway(copies, folder):
    """The same server, where only the gateway knows the names of the sessions, and tells them to the app."""
    from rehearsal.gateway import APP, KEYS, ORG, Copy, Gateway

    gateway = Gateway()
    listening = await gateway.serve()
    copy = await copies.start()
    await copy.ready()
    gateway.copies.append(Copy(copy.port, 1, said=lambda: copy.said.decode()[-32_000:]))
    folder.mkdir()
    for name, key in KEYS.items():
        (folder / name).write_text(key)
    address = gateway.url.replace("http", "ws", 1)
    tell(gateway=gateway.url, organisation=ORG, app=APP, key=KEYS["mint"])
    return listening, Semafore(gateway.url, address, ORG, APP, folder)


async def obey(platform, service, store):
    """Does what the test says, until the test is over."""
    global moved
    loop = asyncio.get_running_loop()
    while line := await loop.run_in_executor(None, sys.stdin.readline):
        order = json.loads(line)
        if name := order.get("open"):
            platform.open.add(name)
        if email := order.get("block"):
            store.block(email)
        moved += order.get("later", 0)
        await service.keeper.look()
        tell(done=order["number"])


async def main():
    copies = listening = None
    try:
        with tempfile.TemporaryDirectory() as folder:
            platform = MadeUp()
            if kind := given.get("server"):
                from rehearsal.copies import Copies

                copies = Copies(None)
                if kind == "semafore":
                    listening, platform = await behind_the_gateway(copies, Path(folder) / "keys")
                else:
                    platform = await own_server(copies)
            identity, app = Identity(), Starlette()
            async with web(identity.app()) as issuer, web(app) as address:
                identity.issuer = issuer
                store = Store(Path(folder) / "data")
                service = Service(
                    address, store, Provider(issuer, CLIENT, "maximus://signed-in"), platform,
                    allow=frozenset({"@example.org"}), limits=Limits(**given.get("limits", {})), clock=clock,
                )
                real = service.app()
                app.router.routes.extend(real.routes)
                app.state.service = service
                async with real.router.lifespan_context(real):
                    tell(address=address)
                    await obey(platform, service, store)
    finally:
        if listening:
            listening.close()
        if copies:
            await copies.close()


try:
    asyncio.run(main())
except Exception as error:
    tell(problem=f"The service ended: {error!r}")
    raise
