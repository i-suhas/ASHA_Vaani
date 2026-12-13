"""Encryption key handling and the public demo mode."""
import base64
import secrets

from cryptography.fernet import Fernet

from app.config import Settings


def test_fernet_key_accepts_valid_and_derives_from_any_secret():
    good = Fernet.generate_key().decode()
    assert Settings(field_encryption_key=good, secret_key="x" * 40).fernet_key == good.encode()
    # a host-generated random value (standard base64 with + and /) is stretched into a valid key, never stored as plain text
    odd = base64.b64encode(secrets.token_bytes(32)).decode()
    Fernet(Settings(field_encryption_key=odd, secret_key="x" * 40).fernet_key)
    # no key at all: still encrypted, derived from SECRET_KEY
    k1 = Settings(field_encryption_key="", secret_key="a" * 40).fernet_key
    k2 = Settings(field_encryption_key="", secret_key="b" * 40).fernet_key
    Fernet(k1)
    assert k1 != k2


def test_demo_env_is_not_production_but_production_refuses_dev_otp():
    assert Settings(env="demo", auth_provider="dev", secret_key="x" * 40).check() == []
    assert any("AUTH_PROVIDER=dev" in p for p in Settings(env="production", auth_provider="dev", secret_key="x" * 40, field_encryption_key="k").check())
