import hashlib
import hmac
import json
import re
from urllib.parse import quote, urljoin, urlsplit
from urllib.error import URLError, HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


_INDEX_NAME = "extera-plugins.json"
_MAX_INDEX_BYTES = 1024 * 1024
_MAX_PLUGIN_BYTES = 2_000_000
_GITHUB_SEGMENT = re.compile(r"[A-Za-z0-9_.-]+")


def _https_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment or parsed.port not in (None, 443)):
        raise ValueError("A plain HTTPS repository URL is required")
    return parsed


def index_url(value):
    value = value.strip()
    if not value or any(c.isspace() or ord(c) < 32 or c == chr(92) for c in value):
        raise ValueError("Invalid repository URL")
    if "://" not in value:
        value = "https://" + value
    parsed = _https_url(value)
    if parsed.hostname not in ("github.com", "www.github.com"):
        if not parsed.path.endswith("/" + _INDEX_NAME):
            raise ValueError("Link to the extera-plugins.json index")
        return parsed.geturl()

    parts = parsed.path.strip("/").split("/")
    if (parsed.query or len(parts) < 2 or
            any(not _GITHUB_SEGMENT.fullmatch(part) or part in {".", ".."} for part in parts)):
        raise ValueError("Invalid GitHub repository link")
    owner, repository = parts[:2]
    repository = repository.removesuffix(".git")
    if repository in ("", ".", ".."):
        raise ValueError("Missing repository")
    if len(parts) >= 5 and parts[2] == "blob" and parts[-1] == _INDEX_NAME:
        parts = [owner, repository, "tree", *parts[3:-1]]
    if len(parts) == 2:
        ref, folders = "HEAD", []
    elif len(parts) >= 4 and parts[2] == "tree":
        ref, folders = parts[3], parts[4:]
    else:
        raise ValueError("Link to the GitHub repository or a branch")
    path = "/".join(quote(part, safe="") for part in [owner, repository, ref, *folders, _INDEX_NAME])
    return "https://raw.githubusercontent.com/" + path


class _HttpsRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def parse_index(data, url, source_url=None):
    if len(data) > _MAX_INDEX_BYTES:
        raise ValueError("Repository index is larger than 1 MiB")
    result = json.loads(data.decode("utf-8-sig"))
    if not isinstance(result, dict) or result.get("schema") != 1:
        raise ValueError("Unsupported repository index schema")
    plugins = result.get("plugins")
    name = result.get("name")
    if not isinstance(name, str) or not name.strip() or not isinstance(plugins, list):
        raise ValueError("Repository name or plugin list is missing")

    entries = []
    seen = set()
    for plugin in plugins:
        if not isinstance(plugin, dict):
            raise ValueError("Invalid plugin entry")
        values = {key: plugin.get(key, "") for key in ("id", "name", "version", "description", "author")}
        if not all(isinstance(values[key], str) for key in values):
            raise ValueError("Invalid plugin metadata")
        plugin_id = values["id"]
        if not all(values[key].strip() for key in ("id", "name", "version")) or plugin_id in seen:
            raise ValueError("Missing or duplicate plugin identity")
        seen.add(plugin_id)
        updated_at = plugin.get("updated_at", "")
        values["updated_at"] = updated_at if isinstance(updated_at, str) else ""
        category = plugin.get("category", [])
        if isinstance(category, str):
            category = [category]
        values["category"] = list(dict.fromkeys(
            tag.strip().lower() for item in category if isinstance(item, str)
            for tag in item.split(",") if tag.strip()))[:3] if isinstance(category, list) else []
        file = plugin.get("file")
        checksum = plugin.get("sha256")
        if isinstance(checksum, str):
            checksum = checksum.lower()
        size = plugin.get("size")
        if (isinstance(file, str) and file and isinstance(checksum, str)
                and re.fullmatch(r"[a-f0-9]{64}", checksum)
                and type(size) is int and 0 < size <= _MAX_PLUGIN_BYTES):
            try:
                file_url = _https_url(urljoin(source_url or url, file))
                if file_url.path.lower().endswith((".plugin",".elyx",".eaf")):
                    values.update(file_url=file_url.geturl(), sha256=checksum, size=size)
            except ValueError:
                pass
        entries.append(values)
    description = result.get("description", "")
    homepage = result.get("homepage", "")
    try:
        homepage = _https_url(homepage).geturl() if isinstance(homepage, str) and homepage else ""
    except ValueError:
        homepage = ""
    return {"name": name, "description": description if isinstance(description, str) else "",
            "url": url, "homepage": homepage, "plugins": entries}


def fetch_index(value):
    url = index_url(value)
    candidates = [url]
    parsed = urlsplit(url)
    parts = parsed.path.lstrip("/").split("/")
    if (parsed.hostname == "raw.githubusercontent.com" and len(parts) >= 4
            and parts[2] != "HEAD" and not parsed.query
            and all(_GITHUB_SEGMENT.fullmatch(p) and p not in (".", "..") for p in parts)):
        candidates.append("https://cdn.jsdelivr.net/gh/" + parts[0] + "/" + parts[1] +
                          "@" + parts[2] + "/" + "/".join(parts[3:]))
    for candidate in candidates:
        request = Request(candidate, headers={"Accept": "application/json", "User-Agent": "AxGram"})
        try:
            with build_opener(_HttpsRedirects()).open(request, timeout=8) as response:
                return parse_index(response.read(_MAX_INDEX_BYTES + 1), url, response.geturl())
        except (URLError, TimeoutError) as error:
            if isinstance(error, HTTPError):
                error.close()
                if error.code not in (404, 429, 500, 502, 503, 504):
                    raise
            if candidate == candidates[-1]:
                raise


def fetch_plugin(entry):
    size = entry["size"]
    url = _https_url(entry["file_url"]).geturl()
    if type(size) is not int or not 0 < size <= _MAX_PLUGIN_BYTES:
        raise ValueError("Unsupported plugin file size")
    request = Request(url, headers={"User-Agent": "AxGram"})
    with build_opener(_HttpsRedirects()).open(request, timeout=10) as response:
        data = response.read(size + 1)
    if len(data) != size or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), entry["sha256"]):
        raise ValueError("Plugin file does not match the size or SHA-256 in its repository index")
    from plugin_bundle import prepare_bytes
    return prepare_bytes(data)
