"""The error for inputs that can't make tables for a run, and the exit status the scripts give it.

The PC refresh builds from an older run when a step exits with EXIT_STATUS; any other failure stops the refresh."""

EXIT_STATUS = 3


class RunRejected(ValueError):
    """The selected run can't make tables (no matching pulls, an unusable snapshot, a full attack table)."""
