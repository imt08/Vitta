"""Auth0 verification, /auth/sync and /me, with real RS256 tokens signed by a local key.

The JWKS and /userinfo endpoints are served by an httpx MockTransport, so nothing here talks
to Auth0.
"""

import json
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx2 import ASGITransport, AsyncClient

from app.api.auth import persona_for
from app.auth.tokens import TokenVerifier
from app.config import Settings
from app.db.base import Base
from app.main import create_app
from app.seed.profiles import PROFILES

DOMAIN = "vitta-test.eu.auth0.com"
ISSUER = f"https://{DOMAIN}/"
AUDIENCE = "https://api.vitta.test"
KID = "test-key-1"


def _private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


SIGNING_KEY = _private_key()
OTHER_KEY = _private_key()


def _jwks() -> dict[str, Any]:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    return {"keys": [{**public, "kid": KID, "use": "sig", "alg": "RS256"}]}


def token(
    sub: str = "google-oauth2|alice",
    *,
    audience: str = AUDIENCE,
    issuer: str = ISSUER,
    expires_in: int = 3600,
    key: rsa.RSAPrivateKey = SIGNING_KEY,
    kid: str = KID,
) -> str:
    now = int(time.time())
    claims = {"sub": sub, "aud": audience, "iss": issuer, "iat": now, "exp": now + expires_in}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


@dataclass
class FakeAuth0:
    emails: dict[str, str] = field(default_factory=dict)
    jwks_calls: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/jwks.json":
            self.jwks_calls += 1
            return httpx.Response(200, json=_jwks())
        if request.url.path == "/userinfo":
            raw = request.headers["Authorization"].removeprefix("Bearer ")
            sub = jwt.decode(raw, options={"verify_signature": False})["sub"]
            return httpx.Response(200, json={"sub": sub, "email": self.emails.get(sub)})
        return httpx.Response(404)


@pytest.fixture
async def api() -> AsyncIterator[tuple[AsyncClient, FakeAuth0]]:
    settings = Settings(
        env="production",
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        openai_api_key="sk-test-not-used",
        cors_origins=["https://vitta.test"],
        auth0_domain=DOMAIN,
        auth0_audience=AUDIENCE,
        dev_emails=["Dev@Vitta.test"],
    )
    fake = FakeAuth0(
        emails={
            "google-oauth2|alice": "Alice@Example.com",
            "google-oauth2|dev": "dev@vitta.test",
            "auth0|alice-again": "alice@example.com",
        }
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        auth0 = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
        app.state.token_verifier = TokenVerifier(DOMAIN, AUDIENCE, auth0)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield client, fake
        await auth0.aclose()


def bearer(raw: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {raw}"}


async def test_sync_creates_and_seeds_the_account_once(api: tuple[AsyncClient, FakeAuth0]) -> None:
    client, fake = api
    first = await client.post("/v1/auth/sync", headers=bearer(token()))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["email"] == "alice@example.com"  # from /userinfo, normalised
    assert body["seeded"] is True and body["seeded_at"]
    assert body["is_dev"] is False

    again = await client.post("/v1/auth/sync", headers=bearer(token()))
    assert again.json()["user_id"] == body["user_id"]
    assert again.json()["seeded_at"] == body["seeded_at"]

    me = await client.get("/v1/me", headers=bearer(token()))
    assert me.status_code == 200
    assert me.json()["user_id"] == body["user_id"]

    conversations = await client.get("/v1/conversations", headers=bearer(token()))
    assert conversations.status_code == 200
    # Keys are fetched once and then served from the cache.
    assert fake.jwks_calls == 1


@pytest.mark.parametrize(
    ("bad_token", "reason"),
    [
        (lambda: token(expires_in=-120), "token expired"),
        (lambda: token(audience="https://someone-else"), "wrong audience"),
        (lambda: token(issuer="https://evil.auth0.com/"), "wrong issuer"),
        (lambda: token(key=OTHER_KEY, kid="rotated-or-forged"), "unknown signing key"),
        (lambda: token(key=OTHER_KEY), "invalid token: InvalidSignatureError"),
        (lambda: "not-a-jwt", "malformed token"),
        (
            lambda: jwt.encode(
                {"sub": "x"}, "a-shared-secret-of-32-bytes-long!", algorithm="HS256"
            ),
            "unexpected signing algorithm",
        ),
    ],
)
async def test_untrustworthy_tokens_are_rejected(
    api: tuple[AsyncClient, FakeAuth0], bad_token: Any, reason: str
) -> None:
    client, _ = api
    response = await client.get("/v1/me", headers=bearer(bad_token()))
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "invalid_token"
    assert error["details"]["reason"] == reason


async def test_valid_token_for_an_unsynced_account_is_401(
    api: tuple[AsyncClient, FakeAuth0],
) -> None:
    client, _ = api
    response = await client.get("/v1/me", headers=bearer(token("google-oauth2|nobody")))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "user_not_synced"


async def test_production_refuses_requests_without_a_token(
    api: tuple[AsyncClient, FakeAuth0],
) -> None:
    client, _ = api
    for response in (
        await client.get("/v1/me"),
        await client.get("/v1/conversations", headers={"X-Dev-Auth0-Id": "google-oauth2|alice"}),
        await client.get("/v1/me", headers={"Authorization": "Basic abc"}),
    ):
        assert response.status_code == 401


async def test_inspector_is_limited_to_dev_emails(api: tuple[AsyncClient, FakeAuth0]) -> None:
    client, _ = api
    await client.post("/v1/auth/sync", headers=bearer(token()))
    dev = await client.post("/v1/auth/sync", headers=bearer(token("google-oauth2|dev")))
    assert dev.json()["is_dev"] is True

    params = {"conversation_id": str(uuid.uuid4())}
    blocked = await client.get("/v1/decision-logs", params=params, headers=bearer(token()))
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "dev_only"
    allowed = await client.get(
        "/v1/decision-logs", params=params, headers=bearer(token("google-oauth2|dev"))
    )
    assert allowed.status_code == 404  # past the gate; the conversation just doesn't exist


async def test_same_email_from_another_sign_in_method_is_a_conflict(
    api: tuple[AsyncClient, FakeAuth0],
) -> None:
    client, _ = api
    await client.post("/v1/auth/sync", headers=bearer(token()))
    other = await client.post("/v1/auth/sync", headers=bearer(token("auth0|alice-again")))
    assert other.status_code == 409
    assert other.json()["error"]["code"] == "email_in_use"


async def test_development_sync_creates_the_local_user_without_a_token() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|sync-test",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            synced = await client.post("/v1/auth/sync")
            assert synced.status_code == 200, synced.text
            assert synced.json()["email"] == "dev-sync-test@dev.local"
            assert synced.json()["is_dev"] is True  # everyone can inspect locally
            assert (await client.get("/v1/me")).status_code == 200


def test_persona_choice_is_stable_and_spread_out() -> None:
    assert persona_for("google-oauth2|alice") == persona_for("google-oauth2|alice")
    chosen = {persona_for(f"auth0|user-{n}") for n in range(60)}
    assert chosen == set(PROFILES)
