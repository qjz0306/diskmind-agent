"""DiskMind Agent. Local, read-only previews for one selected folder."""
from .core import Limits, Preview, ScopeError, scan

__version__ = "0.1.0"
__all__ = ["Limits", "Preview", "ScopeError", "scan", "__version__"]
