from pathlib import Path
import pytest
from app import auth


def test_h1_rejects_missing_short_or_example_tokens():
    assert hasattr(auth, "validate_secret_token"), "auth.validate_secret_token must exist"
    for bad in ("", "short", "specstudio-internal-runner-token", "specstudio-internal-checker-token", "changeme" * 5):
        with pytest.raises(RuntimeError):
            auth.validate_secret_token("RUNNER_TOKEN", bad)

    # 32+ random chars succeeds
    assert auth.validate_secret_token("RUNNER_TOKEN", "x9K2mP7qR4vW8zB1nF6jL3cT5yH0dA2e") == "x9K2mP7qR4vW8zB1nF6jL3cT5yH0dA2e"
