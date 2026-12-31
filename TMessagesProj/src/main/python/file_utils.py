# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in EXTERAGRAM_ADDITIONAL_TERMS.md at the root of the repository.
import os
from typing import Optional, List
from pathlib import Path
from extera_utils.keywords import sdk_keywords


__all__ = ["get_cache_dir", "get_files_dir", "ensure_dir_exists", "read_file",
           "get_plugins_dir", "write_file", "list_dir"]


def get_plugins_dir():
    directory = Path(get_files_dir()) / "ax_plugins" / "data"
    directory.mkdir(parents=True, exist_ok=True)
    return str(directory)


def get_images_dir() -> str:
    from org.telegram.messenger import FileLoader
    return FileLoader.getDirectory(FileLoader.MEDIA_DIR_IMAGE).getAbsolutePath()

def get_videos_dir() -> str:
    from org.telegram.messenger import FileLoader
    return FileLoader.getDirectory(FileLoader.MEDIA_DIR_VIDEO).getAbsolutePath()

def get_audios_dir() -> str:
    from org.telegram.messenger import FileLoader
    return FileLoader.getDirectory(FileLoader.MEDIA_DIR_AUDIO).getAbsolutePath()

def get_documents_dir() -> str:
    from org.telegram.messenger import FileLoader
    return FileLoader.getDirectory(FileLoader.MEDIA_DIR_DOCUMENT).getAbsolutePath()

def list_dir(
    path: str,
    recursive: bool = False,
    include_files: bool = True,
    include_dirs: bool = False,
    extensions: Optional[List[str]] = None
) -> List[str]:
    if not isinstance(recursive, bool):
        # Older AxGram callers passed extensions as the second positional argument.
        return sorted(Path(item).name for item in list_dir(path, extensions=recursive))
    if isinstance(extensions, str):
        extensions = [extensions]
    results = []
    if not os.path.isdir(path):
        return results

    if recursive:
        for root, dirs, files in os.walk(path):
            if include_dirs:
                for d in dirs:
                    results.append(os.path.join(root, d))
            if include_files:
                for f in files:
                    if not extensions or any(f.endswith(ext) for ext in extensions):
                        results.append(os.path.join(root, f))
    else:
        for item in os.listdir(path):
            full_path = os.path.join(path, item)
            is_dir = os.path.isdir(full_path)
            if (is_dir and include_dirs) or (not is_dir and include_files):
                if not is_dir and extensions and not any(item.endswith(ext) for ext in extensions):
                    continue
                results.append(full_path)
    return results


@sdk_keywords(file_path="path", content="data")
def write_file(path, data, mode="w", encoding="utf-8"):
    if mode not in {"w", "wb", "a", "ab"}:
        raise ValueError("Unsupported write mode")
    path = Path(path).resolve()
    if not any(path.is_relative_to(Path(base).resolve()) for base in (get_plugins_dir(), get_cache_dir())):
        raise ValueError("Use the plugin data or cache directory")
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode.startswith("a"):
        with path.open(mode, encoding=None if "b" in mode else encoding) as stream:
            stream.write(data)
    else:
        from plugin_manager import _write
        _write(path, data if mode == "wb" else data.encode(encoding))


def get_cache_dir():
    from org.telegram.messenger import ApplicationLoader

    return str(ApplicationLoader.applicationContext.getCacheDir().getAbsolutePath())


def get_files_dir():
    from org.telegram.messenger import ApplicationLoader

    return str(ApplicationLoader.applicationContext.getFilesDir().getAbsolutePath())


@sdk_keywords(dir_path="path")
def ensure_dir_exists(path):
    Path(path).mkdir(parents=True, exist_ok=True)


@sdk_keywords(file_path="path")
def read_file(path, mode="r", encoding="utf-8"):
    with open(path, mode, encoding=None if "b" in mode else encoding) as stream:
        return stream.read()

def read_file_bytes(file_path):
    return read_file(file_path, "rb")


def write_file_bytes(file_path, content):
    write_file(file_path, content, "wb")


__all__ += ["read_file_bytes", "write_file_bytes", "get_images_dir",
            "get_videos_dir", "get_audios_dir", "get_documents_dir"]


from dataclasses import dataclass, field
from enum import Enum
from collections.abc import Callable
import secrets
import threading
import re


def delete_file(file_path):
    try:
        path = Path(file_path)
        if path.is_symlink() or not path.is_file():
            return False
        path = path.resolve()
        if not any(path.is_relative_to(Path(base).resolve()) for base in (get_plugins_dir(), get_cache_dir())):
            return False
        path.unlink()
        return True
    except (OSError, ValueError):
        return False


class FilesController:
    """Registered extensions for Telegram's non-restricted open-for-view event."""
    DIRECT_FILE_ICONS = False
    SUPPORT_ICONS = False
    _registry = {}
    _lock = threading.RLock()

    class ExtensionAlreadyRegistered(Exception):
        pass

    class ExtensionNotRegistered(Exception):
        pass

    class SecretInvalid(Exception):
        pass

    class Place(Enum):
        UNKNOWN = 1
        ChatActivity = 2
        FilteredSearchView = 3
        SharedMediaLayout = 4
        SearchDownloadsContainer = 5
        ChannelAdminLogActivity = 6

    @dataclass
    class FileInfo:
        ext: str
        on_click: Callable
        whitelist_places: list = field(default_factory=list, kw_only=True)
        blacklist_places: list = field(default_factory=list, kw_only=True)
        get_icon: Optional[Callable] = field(default=None, kw_only=True)

        def __post_init__(self):
            if self.whitelist_places and self.blacklist_places:
                raise ValueError("Choose either allowed or blocked locations")
            if self.get_icon is not None:
                raise ValueError("Custom file icons are unavailable")
            self.ext = self.ext.lower().lstrip(".")
            if not re.fullmatch("[a-z0-9_+-]{1,32}", self.ext) or not callable(self.on_click):
                raise ValueError("Invalid extension or handler")

    @dataclass
    class OnClickArgs:
        place: object
        file: object
        file_name: str
        message: object
        activity: object
        parent_fragment: object = None

    @classmethod
    def register(cls, file_info):
        from extera_utils import lifecycle
        scope = lifecycle.capture_scope()
        owner = getattr(scope, "ax_instance", lambda: None)()
        if owner is None:
            raise RuntimeError("Register an extension during plugin load")
        return cls._register(owner, file_info)

    @classmethod
    def _register(cls, owner, info):
        if not isinstance(info, cls.FileInfo):
            raise ValueError("Expected FileInfo")
        ext = info.ext
        secret = secrets.token_hex(16)
        handle = object()

        def before(param):
            message, activity, _, restricted = param.args
            if restricted or message is None:
                return
            name = str(message.getDocumentName() or message.getFileName() or "")
            if not name.lower().endswith("." + ext):
                return
            from org.telegram.messenger import FileLoader
            from org.telegram.ui import LaunchActivity
            fragment = LaunchActivity.getSafeLastFragment()
            place = cls.Place.UNKNOWN
            if fragment is not None:
                place = cls.Place.__members__.get(str(fragment.getClass().getSimpleName()), place)
            if (info.whitelist_places and place not in info.whitelist_places) or place in info.blacklist_places:
                return
            file = FileLoader.getInstance(message.currentAccount).getPathToMessage(message.messageOwner)
            if file is None or not file.isFile():
                return
            info.on_click(cls.OnClickArgs(place, file, name, message, activity, fragment))
            param.setResult(True)

        with cls._lock:
            if ext in cls._registry:
                raise cls.ExtensionAlreadyRegistered(ext)
            if owner.stop_event is None or owner.stop_event.is_set():
                raise RuntimeError("Inactive plugin")
            if not hasattr(owner, "_method_hooks"):
                owner._method_hooks = {}
            cls._registry[ext] = (secret, owner, handle)
            owner._method_hooks[handle] = ("openMessageAttachment", 0, None, before, None, (), ())
            def cleanup():
                with cls._lock:
                    if cls._registry.get(ext, (None,))[0] == secret:
                        cls._registry.pop(ext)
                        owner._method_hooks.pop(handle, None)
            owner.register_cleanup(cleanup)
        owner._refresh_hooks()
        return secret

    @classmethod
    def unregister(cls, ext, secret):
        ext = ext.lower().lstrip(".")
        with cls._lock:
            if ext not in cls._registry:
                raise cls.ExtensionNotRegistered(ext)
            token, owner, handle = cls._registry[ext]
            if not secrets.compare_digest(token, secret):
                raise cls.SecretInvalid(ext)
            cls._registry.pop(ext)
        owner.unhook_method(handle)


__all__ += ["FilesController", "delete_file"]
