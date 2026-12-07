"""onion.allowlist: allowlists in the format of a vantage6 node's allowed_algorithms.

The image name parsing is compared with vantage6's own (``get_image_name_wo_tag``, so
this runs in the vantage6 env); the matching rules follow vantage6-node 4.15.3's
``DockerManager.is_docker_image_allowed``.

Run from the repo root (vantage6 env): python -m test.test_allowlist
"""
from vantage6.common.docker.addons import get_image_name_wo_tag

from onion.allowlist import image_allowed, image_name_wo_tag, is_regex_pattern, name_allowed, validate

DIGEST = "sha256:" + "a" * 64

IMAGES = [
    "harbor.org/onion/mnist:1.0",
    "harbor.org/onion/mnist",
    f"harbor.org/onion/mnist@{DIGEST}",
    f"harbor.org/onion/mnist:1.0@{DIGEST}",
    "harbor.org:5000/onion/mnist:dev",
    "localhost/mnist:dev",
    "localhost:5000/mnist",
    "ghcr.io/vantage6/algorithm/demo/average:latest",
    "onion-mnist:dev",
    "library/ubuntu:22.04",
    "index.docker.io/library/ubuntu",
    "docker.io/someone/img:1",
]


def test_name_parsing_as_vantage6():
    for image in IMAGES:
        assert image_name_wo_tag(image) == get_image_name_wo_tag(image), (image, image_name_wo_tag(image),
                                                                         get_image_name_wo_tag(image))
    print("image names without tag: same as vantage6", flush=True)


def test_regex_detection():
    for pattern in ("harbor.org/onion/mnist", "some.name", "onion-mnist:dev"):
        assert not is_regex_pattern(pattern), pattern  # a plain "." doesn't make a regex
    for pattern in (".*", "^harbor", "harbor\\.org/.*", "img:(1|2)", "a+", "x?", "a$", "[ab]", "a{2}"):
        assert is_regex_pattern(pattern), pattern
    print("regex detection: ok", flush=True)


def test_image_matching():
    allowed = [
        "harbor.org/onion/mnist",             # no tag: any tag or digest of this image
        "harbor.org/onion/echo:1.0",          # this tag only
        f"harbor.org/onion/pinned@{DIGEST}",  # this digest only
        "^ghcr\\.io/vantage6/",                # regex, matched at the start
        "^docker\\.io/exact:1$",               # anchored at both ends
    ]
    for image in ("harbor.org/onion/mnist", "harbor.org/onion/mnist:1.0", f"harbor.org/onion/mnist@{DIGEST}",
                  "harbor.org/onion/echo:1.0", f"harbor.org/onion/pinned@{DIGEST}",
                  "ghcr.io/vantage6/algorithm/demo/average:latest", "docker.io/exact:1"):
        assert image_allowed(image, allowed), image
    for image in ("harbor.org/onion/mnist2:1.0",   # another image with the same prefix
                  "harbor.org/onion/echo:2.0", "harbor.org/onion/echo",  # another tag, or no tag (latest)
                  f"harbor.org/onion/echo@{DIGEST}",  # vantage6 would compare digests; Onion fails closed
                  "harbor.org/onion/pinned:1.0",
                  "evil.org/ghcr.io/vantage6/x",   # regexes match at the start
                  "docker.io/exact:10",            # ... and "$" anchors the end
                  "other/ghcr.io/vantage6:1"):
        assert not image_allowed(image, allowed), image

    # matched at the start only, as vantage6 does: without "$", a regex allows longer names
    assert image_allowed("harbor.org/onion/mnist-evil:1", ["^harbor\\.org/onion/mnist"])
    assert image_allowed("anything:1", [".*"]) and not image_allowed("anything:1", [])
    print("image matching: ok", flush=True)


def test_names_and_validation():
    assert name_allowed("examples.mnist", ["examples.mnist"])
    assert not name_allowed("examples.mnist2", ["examples.mnist"])
    assert not name_allowed("examplesXmnist", ["examples.mnist"])  # "." is literal in a plain name
    assert name_allowed("examples.echo", ["^examples\\.(echo|mnist)$"]) and not name_allowed("os", ["^examples\\."])

    assert validate([".*", "img"]) == [".*", "img"]
    for bad in (["*"], ["img:("], "img", [""], [1], None):
        try:
            validate(bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad!r}")
    print("names and validation: ok", flush=True)


if __name__ == "__main__":
    test_name_parsing_as_vantage6()
    test_regex_detection()
    test_image_matching()
    test_names_and_validation()
