"""Compare contracts across Windows/Linux without rewriting the original files."""
from pathlib import Path
import sys


def verify(left: Path, right: Path):
    for name in ('requirements.lock', 'pyproject.toml'):
        if (left / name).read_bytes().replace(b'\r\n', b'\n') != (right / name).read_bytes().replace(b'\r\n', b'\n'):
            raise ValueError('DEPENDENCY_CONTRACT_CHANGED:' + name)


if __name__ == '__main__':
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
