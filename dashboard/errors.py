"""The one error type raised for a condition the reader has to fix."""


class DashboardError(Exception):
    """A condition that stops the build or the drift job, stated for the reader."""
