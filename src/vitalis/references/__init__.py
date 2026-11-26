"""Zero-network curated educational reference catalog."""

from .catalog import (
    ALLOWED_EDUCATIONAL_DOMAINS,
    ReferenceCatalog,
    ReferenceCatalogError,
    ReferenceEntry,
    ReferenceLink,
    load_reference_catalog,
)

__all__ = [
    "ALLOWED_EDUCATIONAL_DOMAINS",
    "ReferenceCatalog",
    "ReferenceCatalogError",
    "ReferenceEntry",
    "ReferenceLink",
    "load_reference_catalog",
]
