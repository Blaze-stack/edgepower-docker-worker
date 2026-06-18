"""Domain exceptions for the EdgePower Docker worker."""


class EdgePowerWorkerError(Exception):
    """Base exception for worker failures."""


class ConfigError(EdgePowerWorkerError):
    """Raised when configuration is missing or invalid."""


class PolicyError(EdgePowerWorkerError):
    """Raised when a job violates local worker policy."""


class DockerExecutionError(EdgePowerWorkerError):
    """Raised when Docker command execution fails unexpectedly."""


class SubmissionError(EdgePowerWorkerError):
    """Raised when result submission fails."""
