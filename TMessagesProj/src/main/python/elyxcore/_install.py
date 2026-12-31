# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in ADDITIONAL_TERMS.md at the root of the repository.

"""Elyx install adapter. Inspection never imports the selected plugin."""
import base64
import zlib
from zipfile import BadZipFile
from urllib.parse import urlsplit
from plugin_requirements import plugin_constraints, version_problem


class ArchiveEncryptionError(ValueError):
    pass


def requirements(meta):
    upstream = meta.get("requires")
    if not isinstance(upstream, dict):
        return plugin_constraints(upstream or meta.get("dependencies") or []), {}
    versions, links = {}, {}
    for key, value in upstream.items():
        # Elyx declares {"provider (1.2)": "https://t.me/..."}.
        # Older AxGram archives use {"provider": ">=1.2"}.
        link = isinstance(value, str) and value.startswith(("https://", "http://", "tg://"))
        if value is None or value == "" or link:
            row = plugin_constraints([key])
        else:
            row = plugin_constraints({key:value})
        name, constraint = next(iter(row.items()))
        if name in versions:
            raise ValueError("Duplicate dependency: " + name)
        versions[name] = constraint
        if link and len(value) <= 1024 and not any(ord(ch) <= 32 for ch in value):
            parsed = urlsplit(value)
            if (parsed.scheme == "https" and parsed.netloc in ("t.me", "telegram.me")
                    and parsed.path.strip("/") and not parsed.query and not parsed.fragment):
                links[name] = value
    return versions, links


def dependency_status(metadata, bundle, active, read_installed):
    versions = bundle.get("versions", {}) if bundle else metadata.get("dependency_versions", {})
    links = bundle.get("dependency_links", {}) if bundle else {}
    rows = []
    for name in metadata.get("__dependencies__", ()):
        constraint = versions.get(name, "")
        current = active.get(name)
        state = "active" if current is not None else "installed"
        try:
            version = current.version if current is not None else read_installed(name)
            if version is None:
                state = "missing"
            elif version_problem(name, constraint, version):
                state = "outdated"
        except (OSError, ValueError, SyntaxError, KeyError, TypeError):
            version, state = None, "invalid"
        rows.append(dict(id=name, constraint=constraint, version=version or "", state=state,
                         link=links.get(name, "")))
    return rows


def read_entries(z, password=None):
    from plugin_bundle import LIMIT
    from pathlib import PurePosixPath
    if len(z.infolist()) > 256:
        raise ValueError("Too many archive entries")
    total = 0
    files, seen = {}, set()
    for entry in z.infolist():
        name = entry.filename
        if (entry.compress_type not in (0, 8) or entry.orig_filename != name
                or name.startswith("/") or chr(92) in name or ":" in name or ".." in name.split("/")
                or str(PurePosixPath(name)) != name.rstrip("/")
                or (entry.external_attr >> 16) & 0o170000 == 0o120000
                or name.rstrip("/") in seen):
            raise ValueError("Invalid or duplicate entry: " + name)
        seen.add(name.rstrip("/"))
        if entry.is_dir():
            continue
        total += entry.file_size
        if total > LIMIT:
            raise ValueError("Unpacked plugin exceeds 2 MB")
        if name.lower().endswith((".pyc", ".so", ".jar", ".pyd", ".dll")):
            raise ValueError("Unsupported executable dependency: " + name)
        if entry.flag_bits & 1 and not password:
            raise ArchiveEncryptionError("Password required")
        try:
            files[name] = z.read(entry, pwd=password)
        except (RuntimeError, BadZipFile, zlib.error) as exc:
            if entry.flag_bits & 1 and not isinstance(exc, NotImplementedError):
                raise ArchiveEncryptionError("Invalid password or damaged archive") from None
            raise
    return files


def prepare_local(encoded, password=None):
    from plugin_bundle import prepare_bytes
    try:
        source = prepare_bytes(base64.b64decode(encoded, validate=True), password=password)
        return {"source":source}
    except ArchiveEncryptionError:
        return {"password_required":True, "retry":bool(password)}
