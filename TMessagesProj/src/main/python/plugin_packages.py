"""Resolve pinned pure Python packages without contacting package indexes at runtime."""
from hashlib import sha256
from pathlib import Path
import os
import tempfile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version
from plugin_requirements import external_requirements, missing_packages
from plugin_wheel_index import WHEELS
from plugin_wheels import read_wheel


def resolve(requests, bundle=None):
    if not requests and not (bundle or {}).get("children"):
        return []
    bundle = bundle or {}
    bundled = bundle.get("included", {})
    catalog = {}
    for row in WHEELS:
        catalog.setdefault(row[0], []).append(row)
    attempts = 0

    def search(chosen):
        nonlocal attempts
        attempts += 1
        if attempts > 512 or len(chosen) > 64:
            raise RuntimeError("Python dependency search limit exceeded")
        included = {**bundled, **{k:r[1] for k,r in chosen.items()}}
        children = {**bundle.get("children", {}), **{k:r[6] for k,r in chosen.items()}}
        # Rebuild the graph on each branch so rejected extras cannot leak.
        nested = set()
        external = external_requirements(requests, included, children, local_children=nested)
        missing = missing_packages(external)
        groups = {}
        for spec in external:
            req = Requirement(spec)
            groups.setdefault(canonicalize_name(req.name), []).append(req)
        pending = {canonicalize_name(Requirement(spec).name) for spec in missing}
        # A shared dependency can import a different copy of the parent from
        # the app, breaking type checks. Keep connected wheels together.
        for key in nested.intersection(catalog):
            if any(all(r[1] in req.specifier for req in groups[key]) for r in catalog[key]):
                pending.add(key)
        if not pending:
            return list(chosen.values())
        options = {}
        for key in sorted(pending):
            limits = groups[key]
            candidates = [r for r in catalog.get(key, ())
                          if all(r[1] in req.specifier for req in limits)]
            if not candidates:
                raise ValueError("Python: " + ", ".join(map(str,limits)))
            options[key] = sorted(candidates,key=lambda r:Version(r[1]),reverse=True)
        key = min(options, key=lambda k:len(options[k]))
        error = None
        for row in options[key]:
            try:
                return search({**chosen, key:row})
            except ValueError as exc:
                error = exc
        raise ValueError(f"Python: {key}: {error}") from error

    try:
        return search({})
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc


def cached(root, row):
    path = Path(root) / ".wheel-cache" / row[3]
    try:
        if path.stat().st_size == row[4]:
            data = path.read_bytes()
            if sha256(data).hexdigest() == row[3]:
                return data
    except FileNotFoundError:
        pass


def fetch(row):
    from urllib.request import build_opener, HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    if not row[2].startswith("https://files.pythonhosted.org/packages/"):
        raise ValueError("Invalid wheel source")
    with build_opener(NoRedirect()).open(row[2], timeout=10) as response:
        return response.read(row[4]+1)


def download(root, rows):
    directory = Path(root) / ".wheel-cache"
    directory.mkdir(mode=0o700, exist_ok=True)
    for row in rows:
        if cached(root,row) is not None:
            continue
        data = fetch(row)
        if len(data)!=row[4] or sha256(data).hexdigest()!=row[3]:
            raise ValueError("SHA-256 mismatch: "+row[0])
        with tempfile.NamedTemporaryFile(dir=directory,delete=False) as tmp:
            tmp.write(data)
        try:
            os.replace(tmp.name,directory/row[3])
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def attach(root, rows, bundle, reserved):
    from plugin_bundle import _module_paths
    result = dict(bundle or dict(meta={},assets={},refmap={}))
    result["children"] = dict(result.get("children",{}))
    sources = result["sources"] = dict(result.get("sources",{}))
    included = result["included"] = dict(result.get("included",{}))
    roots = set(reserved) | {k.split(".")[0] for k in _module_paths(sources)}
    resources = result["resources"] = dict(result.get("resources", {}))
    remaining = 6_000_000
    for row in rows:
        data = cached(root,row)
        if data is None:
            raise ValueError("Python: "+row[0]+"=="+row[1])
        name,version,entries,children,remaining = read_wheel(row[2],data,remaining,resources)
        modules = {k.split(".")[0] for k in _module_paths(entries)}
        if (name,version,sorted(modules),children)!=(row[0],row[1],row[5],row[6]):
            raise ValueError("Unexpected wheel metadata: "+name)
        if roots & modules:
            raise ValueError("Conflicting module: "+name)
        roots.update(modules)
        result["children"][name] = children
        included[name] = version
        sources.update(entries)
    return result
