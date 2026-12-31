# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in ADDITIONAL_TERMS.md at the root of the repository.

"""Host-managed Elyx lifecycle. AxGram owns the Android controller and worker."""
from ._importer import importer
from ._plugin_engine import engine as _runtime

engine = None


def _setup():
    global engine
    if engine is None:
        importer.invalidate_caches()
        engine = _runtime
    return engine


def _stop():
    global engine
    current, engine = engine, None
    if current is None:
        return
    try:
        # The host has already called unload and released Java peers for active
        # plugins. Also discard environments left by interrupted loads.
        for key, env in reversed(list(current.environments.items())):
            current.unloadPlugin(key, env)
    finally:
        importer.invalidate_caches()
