import pytest

from app import main


@pytest.mark.parametrize("secret, origins", [
    ("", "https://app.example"), ("change-me-in-production", "https://app.example"), ("x" * 32, "*"),
])
def test_an_insecure_production_config_refuses_to_start(monkeypatch, secret, origins):
    monkeypatch.setattr(main.settings, "require_secure_config", True)
    monkeypatch.setattr(main.settings, "jwt_secret", secret)
    monkeypatch.setattr(main.settings, "cors_allow_origins", origins)
    with pytest.raises(RuntimeError):
        main.check_config()


def test_a_real_production_config_starts(monkeypatch):
    monkeypatch.setattr(main.settings, "require_secure_config", True)
    monkeypatch.setattr(main.settings, "jwt_secret", "x" * 32)
    monkeypatch.setattr(main.settings, "cors_allow_origins", "https://app.example")
    main.check_config()
