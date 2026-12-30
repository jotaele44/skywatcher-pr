"""The error every provider raises; its own module so that nothing imports in a circle."""


class ProviderError(Exception):
    """Raised for provider misconfiguration or non-recoverable fetch failure."""
