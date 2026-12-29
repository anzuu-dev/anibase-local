"""Builder entry point for AniBase Complete companion staging."""

from anibase.desktop.companion_manifest import (  # noqa: F401
    COMPONENTS,
    EXECUTABLES,
    PLATFORMS,
    load_manifest,
    stage,
    validate,
    validate_sources,
)
