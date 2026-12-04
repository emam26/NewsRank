import pytest

from newsrank.public_sessions import issue_session, verify_session

KEY = b"x" * 32


def test_session_is_random_signed_and_expires_at_boundary():
    token = issue_session(KEY, ttl_seconds=60, now=100)
    session = verify_session(token, KEY, now=159)
    assert session and session["expires_at"] == 160
    assert session["session_id"] != session["profile_id"]
    assert issue_session(KEY, ttl_seconds=60, now=100) != token
    assert verify_session(token, KEY, now=160) is None


def test_tampering_and_wrong_key_are_rejected():
    token = issue_session(KEY, ttl_seconds=60, now=100)
    payload, signature = token.split(".")
    assert verify_session(payload + "." + ("A" if signature[0] != "A" else "B") + signature[1:], KEY, now=100) is None
    assert verify_session(token, b"y" * 32, now=100) is None


@pytest.mark.parametrize("token", [None, "", ".", "a.b.c", "!.x", "é.x", "a." + "A" * 2000])
def test_malformed_tokens_are_rejected(token):
    assert verify_session(token, KEY, now=100) is None


@pytest.mark.parametrize("secret", [b"", b"a" * 31, "x" * 32, None])
def test_invalid_secret_is_rejected(secret):
    with pytest.raises(ValueError, match="secret"):
        issue_session(secret, ttl_seconds=1, now=100)
    with pytest.raises(ValueError, match="secret"):
        verify_session("invalid", secret, now=100)


@pytest.mark.parametrize("ttl", [0, -1, True, 1.5])
def test_invalid_lifetime_is_rejected(ttl):
    with pytest.raises(ValueError, match="lifetime"):
        issue_session(KEY, ttl_seconds=ttl, now=100)
