"""Telemetry source resolution for the console.

One place decides where a run's telemetry comes from.  A source is either a
local file, a public URL, or a public GitHub repository file/folder.  A GitHub
folder is listed through the public contents API so the operator picks a real
file instead of the console guessing one.

No token, credential or private repository is supported on purpose: the console
only reads what an unauthenticated HTTP request can read.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from asteria_ingest import TelemetryBundle, TelemetryError, load_telemetry

SUPPORTED_SUFFIXES = (".csv", ".json", ".jsonl", ".ndjson")
MAX_BYTES = 4_000_000
TIMEOUT = 20
USER_AGENT = "Asteria-telemetry-console/1.0"
GITHUB_API = "https://api.github.com"
GITHUB_HOSTS = {"github.com", "www.github.com"}
GITHUB_RAW_HOST = "raw.githubusercontent.com"


class SourceError(ValueError):
    """Raised when a remote source cannot be resolved or fetched."""


@dataclass(frozen=True)
class RemoteFile:
    """A single downloadable telemetry file."""

    name: str
    url: str
    size: int | None = None
    origin: str = ""


def supported(name: str) -> bool:
    return name.lower().endswith(SUPPORTED_SUFFIXES)


def parse_github_url(url: str) -> tuple[str, str, str | None, str] | None:
    """Return ``(owner, repo, ref, path)`` for a GitHub URL, else ``None``.

    Accepts ``/blob/``, ``/raw/``, ``/tree/`` URLs, raw.githubusercontent.com
    URLs and bare repository URLs.
    """

    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https"):
        return None
    host = parsed.netloc.lower()
    parts = [part for part in parsed.path.split("/") if part]

    if host == GITHUB_RAW_HOST and len(parts) >= 3:
        owner, repo, ref = parts[0], parts[1], parts[2]
        return owner, repo, ref, "/".join(parts[3:])
    if host in GITHUB_HOSTS:
        if len(parts) == 2:
            return parts[0], parts[1], None, ""
        if len(parts) >= 3 and parts[2] in ("blob", "raw"):
            if len(parts) < 5:
                raise SourceError("A GitHub file URL needs /blob/<ref>/<path>.")
            return parts[0], parts[1], parts[3], "/".join(parts[4:])
        if len(parts) >= 3 and parts[2] == "tree":
            ref = parts[3] if len(parts) >= 4 else None
            return parts[0], parts[1], ref, "/".join(parts[4:])
    return None


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})


def fetch_bytes(url: str, *, max_bytes: int = MAX_BYTES, timeout: int = TIMEOUT) -> bytes:
    """Download one public resource, bounded by size and time."""

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SourceError("Only http(s) URLs can be fetched.")
    try:
        with urllib.request.urlopen(_request(url), timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                raise SourceError(f"The source answered HTTP {status}.")
            payload = response.read(max_bytes + 1)
    except urllib.error.HTTPError as error:
        raise SourceError(f"The source answered HTTP {error.code} for {url}.") from error
    except urllib.error.URLError as error:
        raise SourceError(f"Could not reach {url}: {error.reason}") from error
    except TimeoutError as error:
        raise SourceError(f"Timed out after {timeout}s fetching {url}.") from error
    if len(payload) > max_bytes:
        raise SourceError(f"The file is larger than the {max_bytes // 1_000_000} MB limit.")
    if not payload:
        raise SourceError("The source returned an empty file.")
    return payload


def _api_get(url: str, *, timeout: int = TIMEOUT) -> Any:
    try:
        with urllib.request.urlopen(_request(url), timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (403, 404):
            raise SourceError(
                f"GitHub returned HTTP {error.code}. The repository may be private, or the "
                "unauthenticated API rate limit was reached; a direct /blob/ file URL needs no API."
            ) from error
        raise SourceError(f"GitHub returned HTTP {error.code}.") from error
    except urllib.error.URLError as error:
        raise SourceError(f"Could not reach the GitHub API: {error.reason}") from error
    except (TimeoutError, ValueError) as error:
        raise SourceError("The GitHub API answer could not be read.") from error


def _default_branch(owner: str, repo: str) -> str:
    payload = _api_get(f"{GITHUB_API}/repos/{owner}/{repo}")
    branch = payload.get("default_branch") if isinstance(payload, dict) else None
    if not branch:
        raise SourceError(f"GitHub did not report a default branch for {owner}/{repo}.")
    return str(branch)


def _raw_url(owner: str, repo: str, ref: str, path: str) -> str:
    return urllib.parse.urljoin(
        "https://raw.githubusercontent.com/",
        f"{owner}/{repo}/{urllib.parse.quote(ref, safe='')}/{urllib.parse.quote(path, safe='/')}",
    )


def list_github_telemetry(url: str) -> list[RemoteFile]:
    """List the telemetry files behind a GitHub file, folder or repository URL."""

    parsed = parse_github_url(url)
    if parsed is None:
        raise SourceError("That is not a GitHub file, folder or repository URL.")
    owner, repo, ref, path = parsed
    origin = f"{owner}/{repo}"
    if supported(path):
        effective_ref = ref or "HEAD"
        return [RemoteFile(Path(path).name, _raw_url(owner, repo, effective_ref, path), None, origin)]

    effective_ref = ref or _default_branch(owner, repo)
    endpoint = f"{GITHUB_API}/repos/{owner}/{repo}/contents/{urllib.parse.quote(path)}"
    if effective_ref:
        endpoint += "?" + urllib.parse.urlencode({"ref": effective_ref})
    payload = _api_get(endpoint)
    if isinstance(payload, dict):
        name = str(payload.get("name", ""))
        if not supported(name):
            raise SourceError(f"{name or path} is not a CSV, JSON or JSON Lines file.")
        download = payload.get("download_url") or _raw_url(owner, repo, effective_ref, path)
        return [RemoteFile(name, str(download), payload.get("size"), f"{origin}@{effective_ref}")]
    if not isinstance(payload, list):
        raise SourceError("GitHub returned an unexpected listing.")

    files = [
        RemoteFile(
            str(item.get("name", "")),
            str(item.get("download_url") or ""),
            item.get("size"),
            f"{origin}@{effective_ref}",
        )
        for item in payload
        if isinstance(item, dict)
        and item.get("type") == "file"
        and supported(str(item.get("name", "")))
        and item.get("download_url")
    ]
    if not files:
        where = f"{origin}/{path}".rstrip("/")
        raise SourceError(f"No CSV, JSON or JSON Lines file was found in {where}.")
    return sorted(files, key=lambda item: item.name.lower())


def list_remote_telemetry(url: str) -> list[RemoteFile]:
    """Resolve any supported public URL to one file or a folder listing."""

    text = (url or "").strip()
    if not text:
        raise SourceError("Enter a URL first.")
    if parse_github_url(text) is not None:
        return list_github_telemetry(text)
    name = Path(urllib.parse.urlparse(text).path).name
    if not name:
        raise SourceError("The URL does not name a file.")
    if not supported(name):
        raise SourceError("The URL must point at a .csv, .json, .jsonl or .ndjson file.")
    return [RemoteFile(name, text, None, urllib.parse.urlparse(text).netloc)]


def load_remote_telemetry(file: RemoteFile, *, repository_root: Path) -> TelemetryBundle:
    """Download one resolved file and hand it to the normal ingest path."""

    if not supported(file.name):
        raise SourceError(f"{file.name} is not a supported telemetry format.")
    payload = fetch_bytes(file.url)
    try:
        return load_telemetry(payload, filename=file.name, repository_root=repository_root)
    except TelemetryError as error:
        raise SourceError(f"{file.name} could not be read as telemetry: {error}") from error
