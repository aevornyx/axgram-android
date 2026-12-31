import ast
import re
from pathlib import Path

from base_plugin import BasePlugin


_IMPORT_FLAGS = {
    "files": {"pathlib", "shutil", "tempfile", "zipfile", "tarfile"},
    "network": {"socket", "requests", "urllib", "http", "websocket"},
    "background": {"threading", "multiprocessing", "concurrent"},
    "device": {"os", "subprocess", "ctypes", "android"},
    "hooks": {"java", "hook_utils"},
    "dynamic": {"importlib", "marshal", "pickle"},
}
_CALL_FLAGS = {
    "files": {"open", "read_bytes", "write_bytes", "read_text", "write_text", "unlink"},
    "messages": {"send_message", "edit_message", "delete_messages", "add_on_send_message_hook"},
    "hooks": {"hook_method", "hook_all_methods", "hook_constructor", "find_class", "jclass"},
    "dynamic": {"exec", "eval", "compile", "__import__", "getattr"},
}


def analyze_source(source):
    if len(source.encode("utf-8")) > 2_000_000:
        raise ValueError("Plugin source is too large")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return {"findings": [], "incomplete": True}

    entries = {}
    aliases = {}
    def note(flags, name, node):
        for category, names in flags.items():
            if name in names:
                record = entries.setdefault(category, {"total": 0, "examples": [], "symbols": set()})
                record["total"] += 1
                record["symbols"].add(name)
                if len(record["examples"]) < 8:
                    record["examples"].append((name, node.lineno))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                note(_IMPORT_FLAGS, alias.name.split(".")[0], node)
        elif isinstance(node, ast.ImportFrom):
            note(_IMPORT_FLAGS, (node.module or "").split(".")[0], node)
            for alias in node.names:
                note(_CALL_FLAGS, alias.name, node)
                if alias.asname:
                    aliases[alias.asname] = alias.name
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            note(_CALL_FLAGS, name, node)
            if isinstance(node.func, ast.Name) and name in aliases:
                note(_CALL_FLAGS, aliases[name], node)
    for record in entries.values():
        record["symbols"] = sorted(record["symbols"])
    return {"findings": sorted(entries), "incomplete": "dynamic" in entries, "entries": entries}


def analysis_report(sources, opaque=False):
    """Only emit bounded source coordinates and known API names, never source text."""
    import unicodedata
    artifacts, rules = [], {}
    incomplete = opaque
    for index, (path, code) in enumerate(sources.items()):
        report = analyze_source(code)
        incomplete |= report["incomplete"]
        artifact = str(index)
        display = "".join(c for c in path if not unicodedata.category(c).startswith("C"))[-120:]
        artifacts.append({"id": artifact, "name": display, "kind": "python"})
        for key, record in report.get("entries", {}).items():
            rule = rules.setdefault(key, dict(rule=key, severity="caution", evidence_total=0,
                                              evidence=[], values=[]))
            rule["evidence_total"] += record["total"]
            rule["values"] = sorted(set(rule["values"]).union(record["symbols"]))
            for symbol, line in record["examples"][:8-len(rule["evidence"])]:
                rule["evidence"].append(dict(symbol=symbol, location=dict(artifact=artifact, line=line)))
    return dict(findings=sorted(rules), incomplete=incomplete,
                report=dict(analyzer=dict(version="AxGram AST 1"), artifacts=artifacts,
                            max_severity="caution" if rules else "none", findings=list(rules.values())))


def compare_reports(current, previous):
    older = {row["rule"]: set(row["values"]) for row in previous["report"]["findings"]}
    changes = []
    for row in current["report"]["findings"]:
        added = sorted(set(row["values"]) - older.get(row["rule"], set()))
        if added:
            changes.append(dict(row, new_values=added,
                                evidence=[e for e in row["evidence"] if e["symbol"] in added]))
    return {"new_findings": changes}


def read_metadata(source):
    if len(source.encode("utf-8")) > 2_000_000:
        raise ValueError("Plugin source is too large")
    from extera_utils.metadata_parser import from_tree
    tree = ast.parse(source)
    sdk = from_tree(tree)
    # Retain strict validation for identity and typed dependency constraints.
    values = {"__" + k + "__": sdk[k] for k in ("app_version", "sdk_version", "icon")
              if isinstance(sdk.get(k), str)}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if not isinstance(target, ast.Name):
            continue
        if target.id == "__category__":
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                categories = [node.value.value]
            elif isinstance(node.value, (ast.List, ast.Tuple)):
                categories = [item.value for item in node.value.elts
                              if isinstance(item, ast.Constant) and isinstance(item.value, str)]
            else:
                categories = []
            values[target.id] = list(dict.fromkeys(
                part.strip().lower() for category in categories
                for part in category.split(",") if part.strip()))[:3]
        if target.id in ("__dependencies__", "__requirements__"):
            from plugin_requirements import plugin_constraints, split_requirements
            if target.id in values:
                raise ValueError("Duplicate dependency declaration")
            try:
                raw = ast.literal_eval(node.value)
            except (TypeError, ValueError, SyntaxError) as error:
                raise ValueError("Expected literal dependencies") from error
            if target.id == "__dependencies__":
                constraints = plugin_constraints(raw)
                values[target.id] = list(constraints)
                if any(constraints.values()):
                    values["dependency_versions"] = constraints
            else:
                if isinstance(raw,str):
                    raw = split_requirements(raw)
                if not isinstance(raw,(list,tuple)) or not all(isinstance(s,str) for s in raw):
                    raise ValueError("Invalid requirements")
                values[target.id] = list(raw)
        if target.id in ("__id__", "__name__", "__version__", "__author__", "__description__"):
            if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
                raise ValueError(f"{target.id} must be a string literal")
            if target.id in values or not node.value.value.strip():
                raise ValueError(f"Invalid or repeated {target.id}")
            values[target.id] = node.value.value
    if not {"__id__", "__name__"} <= values.keys():
        raise ValueError("Plugin id and name are required")
    return values


def smoke_test():
    fixture = Path(__file__).with_name("hello.plugin")
    source = fixture.read_text(encoding="utf-8")
    metadata = read_metadata(source)
    namespace = {"__name__": "bundled_fixture"}
    exec(compile(source, str(fixture), "exec"), namespace)
    instance = namespace["HelloPlugin"]()
    if not isinstance(instance, BasePlugin):
        raise TypeError("Fixture does not extend BasePlugin")
    instance.on_plugin_load()
    if instance.events != ["loaded"]:
        raise RuntimeError("Plugin did not load")
    instance.on_plugin_unload()
    if instance.events != ["loaded", "unloaded"]:
        raise RuntimeError("Plugin did not unload")
    return f"PASS · {metadata['__name__']} · load / unload"
