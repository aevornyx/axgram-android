"""Shared dependency parsing and preflight. Never imports a requested package."""
from importlib import metadata
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name


def split_requirements(value):
    # A comma may separate packages, specifiers, extras or quoted marker values.
    if not value.strip():
        return []
    parts = []
    start = depth = 0
    quote = None
    for i, char in enumerate(value):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char in "[(":
            depth += 1
        elif char in "])":
            depth -= 1
        elif char == "," and not depth and "@" not in value[start:i]:
            rest = value[i+1:].lstrip()
            if rest and rest[0].isalnum():
                parts.append(value[start:i].strip())
                start = i+1
    return parts + [value[start:].strip()]


def plugin_range(value):
    if value in (None, "", "*"):
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Invalid plugin version constraint")
    value = value.strip()
    spec = ">=" + value if value[0].isdigit() else value
    SpecifierSet(spec)
    return spec


def plugin_constraints(deps):
    import re
    if isinstance(deps, str):
        deps = split_requirements(deps)
    if not isinstance(deps,(list,tuple,dict)):
        raise ValueError("Invalid plugin dependencies")
    result = {}
    for entry in deps:
        if not isinstance(entry,str):
            raise ValueError("Invalid plugin dependency")
        match = re.fullmatch(r"([a-zA-Z][a-zA-Z0-9_-]{1,31})(?:\s*(?:\(([^()]+)\)|([<>=!~].*)))?",entry.strip())
        if not match or match[1] in result:
            raise ValueError("Invalid or duplicate dependency: "+entry)
        value = match[2] or match[3]
        if isinstance(deps,dict):
            if value:
                raise ValueError("Version must be in dictionary value")
            value = deps[entry]
        result[match[1]] = plugin_range(value)
    return result


def version_problem(name, constraint, installed):
    spec = plugin_range(constraint)
    if not spec:
        return None
    try:
        if SpecifierSet(spec).contains(installed or "0", prereleases=True):
            return None
    except ValueError:
        pass
    return name + spec


def missing_packages(requirements):
    missing = set()
    for spec in requirements:
        try:
            req = Requirement(spec)
            if req.marker and not req.marker.evaluate({"extra":""}):
                continue
            if req.url or not req.specifier.contains(metadata.version(req.name), prereleases=True):
                missing.add(spec)
        except (ValueError, metadata.PackageNotFoundError):
            missing.add(spec)
    return sorted(missing)


def external_requirements(requested, included, children, *, local_children=None):
    """Traverse each bundled wheel for its base and all requested extras, once."""
    todo = [(value, "", False) for value in requested]
    visited = set()
    external = {}
    def expand(key, extra):
        if (key, extra) not in visited:
            visited.add((key, extra))
            todo.extend((spec, extra, True) for spec in children.get(key, ()))
    for key in included:
        expand(key, "")
    for value, extra, nested in todo:
        if len(todo) > 4096:
            raise ValueError("Too many wheel dependency edges")
        req = Requirement(value.strip())
        if req.url:
            raise ValueError("Remote requirements unsupported")
        if req.marker and not req.marker.evaluate({"extra": extra}):
            continue
        key = canonicalize_name(req.name)
        if key not in included:
            if nested and local_children is not None:
                local_children.add(key)
            req.marker = None
            external[str(req)] = None
        elif not req.specifier.contains(included[key], prereleases=True):
            raise ValueError("Bundled dependency version mismatch: " + value)
        else:
            for option in sorted(req.extras):
                expand(key, canonicalize_name(option))
    return list(external)

