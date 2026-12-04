"""Environment-driven settings for the CFBD API and the two R2 buckets.

Values are never included in error messages or reprs; only variable names are.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

import dotenv

_R2_FIELDS = ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY", "ENDPOINT")
_SOURCE_PREFIX = "CFB_R2_SOURCE_"
_PROJECT_PREFIX = "CFB_EPA_R2_"
_CALL_LIMIT_VAR = "CFBD_MONTHLY_CALL_LIMIT"

# Fixed order in which missing variables are checked; the first one is reported.
REQUIRED_VARS = (
    "CFBD_API_KEY",
    _CALL_LIMIT_VAR,
    *(_SOURCE_PREFIX + name for name in _R2_FIELDS),
    *(_PROJECT_PREFIX + name for name in _R2_FIELDS),
)


class MissingEnvVar(RuntimeError):  # noqa: N818 (name fixed by interface)
    """A required environment variable is unset or empty."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"Required environment variable {name} is not set (see .env.example)"
        )
        self.name = name


@dataclass(frozen=True)
class R2Settings:
    bucket: str
    account_id: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    endpoint: str


@dataclass(frozen=True)
class Settings:
    cfbd_api_key: str = field(repr=False)
    cfbd_monthly_call_limit: int
    source: R2Settings
    project: R2Settings


def _r2_settings(env: Mapping[str, str], prefix: str) -> R2Settings:
    return R2Settings(
        bucket=env[prefix + "BUCKET"],
        account_id=env[prefix + "ACCOUNT_ID"],
        access_key=env[prefix + "ACCESS_KEY"],
        secret_key=env[prefix + "SECRET_KEY"],
        endpoint=env[prefix + "ENDPOINT"],
    )


def _parse_call_limit(raw: str) -> int:
    try:
        limit = int(raw)
    except ValueError:
        limit = 0
    if limit <= 0:
        raise ValueError(f"{_CALL_LIMIT_VAR} must be a positive integer")
    return limit


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build Settings from ``env``, or from ``.env`` plus the process environment.

    Raises MissingEnvVar for the first unset or empty variable in REQUIRED_VARS
    order, and ValueError if CFBD_MONTHLY_CALL_LIMIT is not a positive integer.
    """
    if env is None:
        dotenv.load_dotenv()
        env = os.environ
    for name in REQUIRED_VARS:
        if not env.get(name):
            raise MissingEnvVar(name)
    return Settings(
        cfbd_api_key=env["CFBD_API_KEY"],
        cfbd_monthly_call_limit=_parse_call_limit(env[_CALL_LIMIT_VAR]),
        source=_r2_settings(env, _SOURCE_PREFIX),
        project=_r2_settings(env, _PROJECT_PREFIX),
    )
