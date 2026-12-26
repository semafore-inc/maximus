import asyncio

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519


@pytest.fixture
def run():
    """Runs a scene in real time, but never for long."""

    def go(scene, seconds=20):
        async def limited():
            async with asyncio.timeout(seconds):
                return await scene

        return asyncio.run(limited())

    return go


@pytest.fixture(scope="session")
def keys():
    """A key pair that was made for this test run."""
    private = ed25519.Ed25519PrivateKey.generate()
    return (
        private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode(),
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode(),
    )
