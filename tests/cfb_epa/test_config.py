import pytest

from cfb_epa.config import REQUIRED_VARS, MissingEnvVar, load_settings


def _full_env() -> dict[str, str]:
    env = {name: f"SECRETVALUE123_{name}" for name in REQUIRED_VARS}
    env["CFBD_MONTHLY_CALL_LIMIT"] = "1000"
    return env


def test_complete_env_loads_settings():
    env = _full_env()

    settings = load_settings(env)

    assert settings.cfbd_monthly_call_limit == 1000
    assert settings.source.bucket == env["CFB_R2_SOURCE_BUCKET"]
    assert settings.project.secret_key == env["CFB_EPA_R2_SECRET_KEY"]


@pytest.mark.parametrize("missing", REQUIRED_VARS)
def test_missing_var_raises_naming_only_that_var(missing):
    env = _full_env()
    del env[missing]

    with pytest.raises(MissingEnvVar) as excinfo:
        load_settings(env)

    message = str(excinfo.value)
    assert missing in message
    assert "SECRETVALUE123" not in message


def test_empty_string_var_counts_as_missing():
    env = _full_env()
    env["CFB_EPA_R2_BUCKET"] = ""

    with pytest.raises(MissingEnvVar, match="CFB_EPA_R2_BUCKET"):
        load_settings(env)


@pytest.mark.parametrize("bad", ["SECRETVALUE123", "0", "-5", "1.5"])
def test_invalid_call_limit_raises_naming_var_without_value(bad):
    env = _full_env()
    env["CFBD_MONTHLY_CALL_LIMIT"] = bad

    with pytest.raises(ValueError) as excinfo:
        load_settings(env)

    assert "CFBD_MONTHLY_CALL_LIMIT" in str(excinfo.value)
    assert bad not in str(excinfo.value)


def test_settings_repr_hides_secrets():
    env = _full_env()

    text = repr(load_settings(env))

    for name in (
        "CFBD_API_KEY",
        "CFB_R2_SOURCE_ACCESS_KEY",
        "CFB_R2_SOURCE_SECRET_KEY",
        "CFB_EPA_R2_ACCESS_KEY",
        "CFB_EPA_R2_SECRET_KEY",
    ):
        assert env[name] not in text
