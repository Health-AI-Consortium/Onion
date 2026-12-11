"""Load this node's MNIST data from IDX files.

The directory comes from ``DATA_PATH`` (set per node) and defaults to the full
dataset in the Onion repo's ``test/test_data/MNIST`` (for the tests). Accepts both the original file names
(``t10k-*``) and the ones written by ``test/test_data/load_MNIST.partition_MNIST``
(``test-*``).
"""
import os
import struct
from pathlib import Path

import numpy as np

# the Onion repo root when run from it (in an image there is no such directory: set DATA_PATH)
DEFAULT_DATA_PATH = Path(__file__).resolve().parent.parent.parent.parent / "test" / "test_data" / "MNIST"


def read_idx(path) -> np.ndarray:
    data = Path(path).read_bytes()
    magic = struct.unpack(">I", data[:4])[0]
    if magic == 2049:  # labels
        return np.frombuffer(data, dtype=np.uint8, offset=8)
    if magic == 2051:  # images
        _, n, rows, cols = struct.unpack(">IIII", data[:16])
        return np.frombuffer(data, dtype=np.uint8, offset=16).reshape(n, rows, cols)
    raise ValueError(f"{path}: not an MNIST IDX file (magic {magic})")


def _find(base: Path, *names: str) -> Path:
    for name in names:
        if (base / name).exists():
            return base / name
    raise FileNotFoundError(f"None of {names} found in {base}")


def load_mnist(base_path=None):
    """Return ``((x_train, y_train), (x_test, y_test))`` as uint8 numpy arrays."""
    base = Path(base_path or os.environ.get("DATA_PATH", DEFAULT_DATA_PATH))
    x_train = read_idx(_find(base, "train-images.idx3-ubyte"))
    y_train = read_idx(_find(base, "train-labels.idx1-ubyte"))
    x_test = read_idx(_find(base, "t10k-images.idx3-ubyte", "test-images.idx3-ubyte"))
    y_test = read_idx(_find(base, "t10k-labels.idx1-ubyte", "test-labels.idx1-ubyte"))
    return (x_train, y_train), (x_test, y_test)
