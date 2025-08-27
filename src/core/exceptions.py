class ConfigError(Exception):
    """Raised when there is an error in configuration loading or validation."""
    pass

class NotValidMethod(Exception):
    """Raised when an invalid load balancing method is specified."""
    pass