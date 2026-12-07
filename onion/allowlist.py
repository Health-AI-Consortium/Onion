"""Allowlists in the format of a vantage6 node's ``policies.allowed_algorithms``.

A Flare site admin can copy entries from a vantage6 4 node configuration, and an image
is then allowed (or not) as it would be on that node. The rules, as in vantage6-node
4.15.3 (``DockerManager.is_docker_image_allowed``):

- An entry is a **regular expression** if it contains any of ``* \\ ? $ ^ [ ] ( ) { }
  | +`` (a plain ``.`` doesn't count: ``some.name`` is a name). It must match at the
  *start* of the image (``re.match``); add ``$`` to match the whole image.
- Any other entry is an **image name**. It allows that exact image, and if it has no
  tag or digest, any tag or digest of it: ``harbor.org/onion/mnist`` allows
  ``harbor.org/onion/mnist:1.0`` and ``harbor.org/onion/mnist@sha256:...``.

One difference: a vantage6 node also allows an image whose registry digest equals that
of an entry with a tag (e.g. entry ``img:1.0``, image ``img@sha256:<the same image>``),
which needs the registry. Onion doesn't look up digests, so it refuses such an image
(fail closed): list the reference that is sent, or the image without a tag.

Unlike a vantage6 node, an empty list allows nothing (use ``[".*"]`` to allow
anything); and invalid regular expressions are an error when the list is loaded.

:func:`name_allowed` applies the same format to plain names, e.g. Python packages:
regular expressions as above, otherwise an exact match.
"""
from __future__ import annotations

import re

# as DockerManager._is_regex_pattern in vantage6-node 4.15.3
REGEX_CHARS = ("*", "\\", "?", "$", "^", "[", "]", "(", ")", "{", "}", "|", "+", r"\.")

DEFAULT_REGISTRY = "docker.io"


def is_regex_pattern(pattern: str) -> bool:
    """Whether an allowlist entry is a regular expression (see the module docs)."""
    return any(c in pattern for c in REGEX_CHARS)


def validate(patterns: list[str], what: str = "allowlist") -> list[str]:
    """``patterns`` if they are a list of valid entries, else ``ValueError``."""
    if not isinstance(patterns, list) or not all(isinstance(p, str) and p for p in patterns):
        raise ValueError(f"{what} must be a list of non-empty strings, not {patterns!r}")
    for pattern in patterns:
        if is_regex_pattern(pattern):
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"{what}: invalid regular expression {pattern!r}: {e} "
                                 '(".*" matches anything; "*" alone is not valid)') from None
    return patterns


# --- image names, as docker-py parses them (docker.utils / docker.auth, 7.1.0) ------

def _parse_repository_tag(name: str) -> tuple[str, str | None]:
    parts = name.rsplit("@", 1)
    if len(parts) == 2:
        return parts[0], parts[1]
    parts = name.rsplit(":", 1)
    if len(parts) == 2 and "/" not in parts[1]:
        return parts[0], parts[1]
    return name, None


def _resolve_repository_name(name: str) -> tuple[str, str]:
    if "://" in name:
        raise ValueError(f"repository name cannot contain a scheme ({name})")
    parts = name.split("/", 1)
    if len(parts) == 1 or ("." not in parts[0] and ":" not in parts[0] and parts[0] != "localhost"):
        registry, repository = DEFAULT_REGISTRY, name
    else:
        registry, repository = parts
    if registry[0] == "-" or registry[-1] == "-":
        raise ValueError(f"invalid index name ({registry}): cannot begin or end with a hyphen")
    if registry == f"index.{DEFAULT_REGISTRY}":
        registry = DEFAULT_REGISTRY
    return registry, repository


def image_name_wo_tag(image: str) -> str:
    """The image without its tag and digest, as vantage6's ``get_image_name_wo_tag``:
    ``ghcr.io/org/img:1.0`` → ``ghcr.io/org/img``; ``img:1.0`` → ``img`` (Docker Hub)."""
    repository, tag = _parse_repository_tag(image)
    if tag and tag.startswith("sha256:"):
        repository, _ = _parse_repository_tag(repository)  # e.g. img:1.0@sha256:...
    registry, repository = _resolve_repository_name(repository)
    return repository if registry == DEFAULT_REGISTRY else f"{registry}/{repository}"


def image_allowed(image: str, patterns: list[str]) -> bool:
    """Whether ``image`` is allowed by ``patterns`` (see the module docs)."""
    try:
        image_wo_tag = image_name_wo_tag(image)
    except ValueError:
        image_wo_tag = None
    for pattern in patterns:
        if is_regex_pattern(pattern):
            if re.match(pattern, image):
                return True
        elif pattern == image or pattern == image_wo_tag:
            return True
    return False


def name_allowed(name: str, patterns: list[str]) -> bool:
    """Whether a plain name (e.g. a package) is allowed: regular expressions match at
    the start, other entries must be equal."""
    return any(re.match(p, name) if is_regex_pattern(p) else p == name for p in patterns)
