"""Test that Endpoint accepts timeout values up to 300 seconds (and rejects 301+).

This test verifies the source-level fix for allowing integration timeouts above 30 seconds,
enabling LLM planning calls that take 30-45 seconds on qwen3.8:27b via Ollama.
"""

import pytest
from nachtlabs.integrations.transport import Endpoint


class TestEndpointTimeoutSecondsValidation:
    """Test cases for Endpoint.validate() timeout_seconds constraint."""

    def test_timeout_zero_rejected(self) -> None:
        """timeout_seconds=0 must be rejected (minimum is 1)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=0,
            allow_private=True,
            allow_http=False,
        )
        with pytest.raises(Exception):  # Catch ProviderError or ValueError
            endpoint.validate()

    def test_timeout_15_accepted(self) -> None:
        """timeout_seconds=15 must be accepted (original default)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=15,
            allow_private=True,
            allow_http=False,
        )
        endpoint.validate()  # Should not raise

    def test_timeout_30_accepted(self) -> None:
        """timeout_seconds=30 must still be accepted (old boundary is valid)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=30,
            allow_private=True,
            allow_http=False,
        )
        endpoint.validate()  # Should not raise

    def test_timeout_120_accepted(self) -> None:
        """timeout_seconds=120 must be accepted (new capability for LLM planning)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=120,
            allow_private=True,
            allow_http=False,
        )
        endpoint.validate()  # Should not raise

    def test_timeout_300_accepted(self) -> None:
        """timeout_seconds=300 must be accepted (new maximum boundary)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=300,
            allow_private=True,
            allow_http=False,
        )
        endpoint.validate()  # Should not raise

    def test_timeout_301_rejected(self) -> None:
        """timeout_seconds=301 must be rejected (exceeds new maximum of 300)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=301,
            allow_private=True,
            allow_http=False,
        )
        with pytest.raises(Exception):  # Catch ProviderError or ValueError
            endpoint.validate()

    def test_timeout_60_accepted(self) -> None:
        """timeout_seconds=60 must be accepted (typical for medium workloads)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=60,
            allow_private=True,
            allow_http=False,
        )
        endpoint.validate()  # Should not raise

    def test_timeout_45_accepted(self) -> None:
        """timeout_seconds=45 must be accepted (covers the observed ~30-45s LLM planning)."""
        endpoint = Endpoint(
            url="https://192.168.1.50",
            addresses=("192.168.1.50",),
            timeout_seconds=45,
            allow_private=True,
            allow_http=False,
        )
        endpoint.validate()  # Should not raise
