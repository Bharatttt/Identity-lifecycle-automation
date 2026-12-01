"""Demo data setup.

The runtime files (mock AD directory and previous HR snapshot) change every
time APPLY_MOCK runs, so they are NOT committed to Git. Instead, the repo
ships clean starting copies in seed/. This module copies them into place.
"""

import shutil
from pathlib import Path
from typing import List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = PROJECT_ROOT / "seed"
SEED_AD_FILE = SEED_DIR / "ad_directory.json"
SEED_SNAPSHOT_FILE = SEED_DIR / "previous_hr_snapshot.json"

RUNTIME_AD_FILE = PROJECT_ROOT / "mock_data" / "ad_directory.json"
RUNTIME_SNAPSHOT_FILE = PROJECT_ROOT / "state" / "previous_hr_snapshot.json"


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def ensure_demo_state(
    directory_file: Path = RUNTIME_AD_FILE,
    state_file: Path = RUNTIME_SNAPSHOT_FILE,
) -> List[str]:
    """Create missing runtime files from seed/. Never overwrites existing files."""
    created = []

    if not directory_file.exists():
        _copy(SEED_AD_FILE, directory_file)
        created.append(str(directory_file.name))

    if not state_file.exists():
        _copy(SEED_SNAPSHOT_FILE, state_file)
        created.append(str(state_file.name))

    return created


def reset_demo_state(
    directory_file: Path = RUNTIME_AD_FILE,
    state_file: Path = RUNTIME_SNAPSHOT_FILE,
) -> None:
    """Overwrite runtime files with the seed copies so the demo can be replayed."""
    _copy(SEED_AD_FILE, directory_file)
    _copy(SEED_SNAPSHOT_FILE, state_file)


if __name__ == "__main__":
    reset_demo_state()
    print("Demo data reset from seed/.")
