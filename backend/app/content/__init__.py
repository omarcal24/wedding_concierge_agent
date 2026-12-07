"""The wedding this deployment serves, read from the folder named by ``WEDDING_DIR``.

Nothing in the application assumes a particular wedding: names, dates, places and fixed
replies all come from here.
"""

from backend.app.content.loader import (
    WeddingContent,
    WeddingContentError,
    get_content,
    load_content,
)

__all__ = ["WeddingContent", "WeddingContentError", "get_content", "load_content"]
