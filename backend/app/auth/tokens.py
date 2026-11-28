"""Auth0 access-token verification (08_api.md, "Verification flow per request").

Tokens are RS256 JWTs signed by the tenant. The public keys come from the tenant's JWKS
endpoint and are cached for an hour. A token signed with a key we haven't seen triggers one
early refresh, which is how Auth0 key rotation gets picked up, but at most once a minute so a
flood of forged tokens can't turn into a flood of requests to Auth0.
"""

import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

JWKS_TTL_SECONDS = 3600.0
JWKS_MIN_REFRESH_SECONDS = 60.0
CLOCK_LEEWAY_SECONDS = 30


class InvalidTokenError(Exception):
    """The token can't be trusted. The message is safe to log; it never contains the token."""


class AuthProviderError(Exception):
    """Auth0 itself couldn't be reached, so we can't tell whether the token is good."""


@dataclass(frozen=True)
class TokenClaims:
    sub: str
    email: str | None = None
    name: str | None = None


class TokenVerifier:
    def __init__(self, domain: str, audience: str, http_client: httpx.AsyncClient) -> None:
        self.issuer = f"https://{domain}/"
        self.audience = audience
        self.jwks_url = f"https://{domain}/.well-known/jwks.json"
        self.userinfo_url = f"https://{domain}/userinfo"
        self.http_client = http_client
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0

    async def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("malformed token") from exc
        if header.get("alg") != "RS256":
            raise InvalidTokenError("unexpected signing algorithm")
        key = await self._key(str(header.get("kid", "")))
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                leeway=CLOCK_LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise InvalidTokenError("token expired") from exc
        except jwt.InvalidAudienceError as exc:
            raise InvalidTokenError("wrong audience") from exc
        except jwt.InvalidIssuerError as exc:
            raise InvalidTokenError("wrong issuer") from exc
        except jwt.PyJWTError as exc:
            raise InvalidTokenError(f"invalid token: {type(exc).__name__}") from exc
        email = claims.get("email")
        name = claims.get("name")
        return TokenClaims(
            sub=str(claims["sub"]),
            email=email if isinstance(email, str) else None,
            name=name if isinstance(name, str) else None,
        )

    async def userinfo(self, token: str) -> dict[str, Any]:
        """Email and name for a new user. Access tokens don't carry them by default."""
        try:
            response = await self.http_client.get(
                self.userinfo_url, headers={"Authorization": f"Bearer {token}"}
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AuthProviderError(f"userinfo failed: {type(exc).__name__}") from exc
        return body if isinstance(body, dict) else {}

    async def _key(self, kid: str) -> jwt.PyJWK:
        now = time.monotonic()
        stale = now - self._fetched_at > JWKS_TTL_SECONDS
        unknown = kid not in self._keys and now - self._fetched_at > JWKS_MIN_REFRESH_SECONDS
        if stale or unknown:
            await self._refresh()
        key = self._keys.get(kid)
        if key is None:
            raise InvalidTokenError("unknown signing key")
        return key

    async def _refresh(self) -> None:
        try:
            response = await self.http_client.get(self.jwks_url)
            response.raise_for_status()
            jwks = jwt.PyJWKSet.from_dict(response.json())
        except (httpx.HTTPError, ValueError, jwt.PyJWTError) as exc:
            if self._keys:
                # Keep serving with the keys we have (an Auth0 blip shouldn't log people out),
                # and try again in a minute rather than on every request.
                self._fetched_at = time.monotonic() - JWKS_TTL_SECONDS + JWKS_MIN_REFRESH_SECONDS
                return
            raise AuthProviderError(f"JWKS fetch failed: {type(exc).__name__}") from exc
        self._keys = {key.key_id: key for key in jwks.keys if key.key_id}
        self._fetched_at = time.monotonic()
