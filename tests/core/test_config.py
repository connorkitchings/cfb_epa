"""
Test cases for the core configuration.
"""

import pytest

pytest.importorskip("pydantic_settings")

from vibe_coding.core.config import settings  # noqa: E402


def test_project_name():
    assert settings.PROJECT_NAME == "Vibe Coding Data Science Template"
