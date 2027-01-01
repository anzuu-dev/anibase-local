"""Builder entry point for AniBase companion staging."""

from anibase.desktop.companion_manifest import (  # noqa: F401
    BUNDLE_DIR,
    COMPONENTS,
    EXECUTABLES,
    PLATFORMS,
    load_manifest,
    stage,
    validate,
    validate_sources,
)
