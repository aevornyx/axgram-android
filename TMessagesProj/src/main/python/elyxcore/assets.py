from plugin_bundle import Asset, Assets, AssetNotFoundException, AssetsDirNotFoundException

from pathlib import Path
from plugin_bundle import _document, normalize_name


def load_data_file(path, plzip=None):
    """Read the same bounded JSON/YAML format from disk and zip archives."""
    if plzip is None:
        path = Path(path)
        name = path.name
        stream = path.open("rb")
    else:
        info = plzip.getinfo(path) if isinstance(path, str) else path
        name = info.filename
        stream = plzip.open(info)
    with stream:
        if not name.endswith((".json", ".yml", ".yaml")):
            return {}
        return _document(name, stream.read(65537))
