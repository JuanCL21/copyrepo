"""CopyRepo: Deterministic open-source repository discovery and health auditing."""

from copyrepo.config import Settings, configure_stderr_logging, load_dotenv_file

__all__ = ["Settings", "configure_stderr_logging", "load_dotenv_file", "__version__"]
__version__ = "0.2.0"
