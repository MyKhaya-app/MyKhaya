from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from authlib.jose import JsonWebKey, jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr

from mykhaya.apple_auth import (
    AppleAuthenticationError,
    ApplePendingIdentity,
    apple_client_identifier,
    authorization_url,
    build_client_secret,
    consume_pending_identity,
    load_pending_identity,
    store_pending_identity,
    verify_identity_token,
)
from mykhaya.auth_providers import external_auth_provider_status
from mykhaya.config import Settings


def apple_settings(private_key: str | None = None, **overrides: Any) -> Settings:
    if private_key is None:
        # Apple Sign In client secrets use ES256 with a provider-required P-256 key.
        # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
        private = ec.generate_private_key(ec.SECP256R1())
        private_key = private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
    values: dict[str, Any] = {
        "secret_key": "test-only-secret-key-never-used-in-production-1234",
        "apple_sign_in_enabled": True,
        "apple_service_id": "com.example.web",
        "apple_team_id": "TEAM123",
        "apple_key_id": "KEY123",
        "apple_private_key": SecretStr(private_key),
        "public_web_url": "http://localhost:8080",
    }
    values.update(overrides)
    return Settings(**values)


def signing_material() -> tuple[str, dict[str, Any]]:
    # Apple identity-token fixtures must remain ES256/P-256 compatible.
    # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
    private = ec.generate_private_key(ec.SECP256R1())
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    public_jwk = JsonWebKey.import_key(public_pem).as_dict(is_private=False)
    public_jwk["kid"] = "APPLE-KID"
    return private_pem, public_jwk


def signed_token(private_pem: str, **claims: Any) -> str:
    now = datetime.now(UTC)
    payload = {
        "iss": "https://appleid.apple.com",
        "aud": "com.example.web",
        "sub": "apple-subject-123",
        "nonce": "expected-nonce",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "email": "relay@example.com",
        "email_verified": True,
    }
    payload.update(claims)
    encoded = jwt.encode({"alg": "ES256", "kid": "APPLE-KID"}, payload, private_pem)
    return encoded.decode() if isinstance(encoded, bytes) else encoded


class FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self.payload


class FakeClient:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get(self, _url: str) -> FakeResponse:
        return self.response


def test_authorization_url_contains_state_nonce_and_exact_redirect() -> None:
    settings = apple_settings()
    url = authorization_url(settings, "state-value", "nonce-value")
    assert "client_id=com.example.web" in url
    assert "response_mode=form_post" in url
    assert "scope=name+email" in url
    assert "state=state-value" in url
    assert "nonce=nonce-value" in url
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A8080%2Fapi%2Fv1%2Fauth%2Fapple%2Fcallback" in url


def test_client_secret_is_signed_server_side_and_never_uses_public_response_data() -> None:
    private_pem, _public_jwk = signing_material()
    settings = apple_settings(private_pem)
    token = build_client_secret(settings, now=1_700_000_000)
    claims = jwt.decode(token, settings.apple_private_key.get_secret_value())
    assert claims["iss"] == "TEAM123"
    assert claims["sub"] == apple_client_identifier(settings)
    assert "apple_private_key" not in external_auth_provider_status(settings, "apple").public_dict()


@pytest.mark.asyncio
async def test_identity_token_requires_issuer_audience_nonce_subject_and_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private_pem, public_jwk = signing_material()
    settings = apple_settings(private_pem, apple_key_id="APPLE-KID")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda timeout: FakeClient(FakeResponse({"keys": [public_jwk]})),
    )

    claims = await verify_identity_token(settings, signed_token(private_pem), "expected-nonce")
    assert claims["sub"] == "apple-subject-123"
    assert claims["email"] == "relay@example.com"

    for invalid in (
        {"iss": "https://evil.example"},
        {"aud": "wrong-client"},
        {"nonce": "wrong-nonce"},
        {"sub": ""},
        {"exp": 1},
    ):
        with pytest.raises(AppleAuthenticationError):
            await verify_identity_token(
                settings, signed_token(private_pem, **invalid), "expected-nonce"
            )


@pytest.mark.asyncio
async def test_invalid_signature_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    private_pem, public_jwk = signing_material()
    other_private_pem, _ = signing_material()
    settings = apple_settings(private_pem, apple_key_id="APPLE-KID")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda timeout: FakeClient(FakeResponse({"keys": [public_jwk]})),
    )
    with pytest.raises(AppleAuthenticationError):
        await verify_identity_token(settings, signed_token(other_private_pem), "expected-nonce")


@pytest.mark.asyncio
async def test_pending_apple_identity_is_opaque_single_use_and_keeps_private_relay_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mykhaya import apple_auth

    class FakeRedis:
        values: dict[str, str] = {}

        @classmethod
        def from_url(cls, *_args, **_kwargs):
            return cls()

        async def set(self, key, value, **_kwargs):
            self.values[key] = value
            return True

        async def get(self, key):
            return self.values.get(key)

        async def getdel(self, key):
            return self.values.pop(key, None)

        async def aclose(self):
            return None

    FakeRedis.values.clear()
    monkeypatch.setattr(apple_auth, "Redis", FakeRedis)
    settings = apple_settings(redis_url="redis://test")
    transaction = "pending-transaction-1234567890"
    await store_pending_identity(
        settings,
        transaction,
        ApplePendingIdentity(
            transaction_id=transaction,
            subject="apple-subject",
            provider_email="relay@privaterelay.appleid.com",
            email_verified=True,
            display_name="Apple User",
            can_register=True,
            return_path="/home",
        ),
    )
    loaded = await load_pending_identity(settings, transaction)
    assert loaded is not None
    assert loaded.provider_email == "relay@privaterelay.appleid.com"
    assert "id_token" not in next(iter(FakeRedis.values.values()))
    consumed = await consume_pending_identity(settings, transaction)
    assert consumed is not None
    assert await consume_pending_identity(settings, transaction) is None
