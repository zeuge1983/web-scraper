"""Web-to-PDF hardware manual generator."""

import warnings

warnings.filterwarnings("ignore", message=".*SOCKS support.*")
warnings.filterwarnings("ignore", category=FutureWarning, module="fitz")

__version__ = "0.1.0"
