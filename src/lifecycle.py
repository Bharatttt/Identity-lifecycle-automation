import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = PROJECT_ROOT / "state" / "previous_hr_snapshot.json"

TRACKED_MOVER_FIELDS = ("department", "role", "manager_email")


def load_previous_snapshot(
    state_file: Path = STATE_FILE,
) -> Dict[str, Dict[str, str]]:
    if not state_file.exists():
        return {}

    with state_file.open(mode="r", encoding="utf-8") as file:
        previous_users = json.load(file)

    return {
        user["employee_id"]: user
        for user in previous_users
    }


def classify_user(
    current_user: Dict[str, str],
    previous_user: Optional[Dict[str, str]],
) -> Tuple[str, Dict[str, Dict[str, str]]]:
    if current_user["status"] == "terminated":
        # Already processed as a leaver in an earlier run: nothing new to do.
        if previous_user is not None and previous_user.get("status") == "terminated":
            return "UNCHANGED", {}
        return "LEAVER", {}

    if previous_user is None:
        # New hire (even one who starts on leave: the planner suspends the
        # new account straight away in that case).
        return "JOINER", {}

    previous_status = previous_user.get("status", "active")

    if current_user["status"] == "leave":
        # Lifecycle state ACTIVE -> SUSPENDED: disable sign-in, KEEP access,
        # because the person is coming back.
        if previous_status == "leave":
            return "UNCHANGED", {}
        return "LEAVE_OF_ABSENCE", {}

    changes = _tracked_changes(previous_user, current_user)

    if previous_status in ("leave", "terminated"):
        # Lifecycle state SUSPENDED/TERMINATED -> ACTIVE: back from leave, or
        # rehired. Re-enable the account and re-check access (role may differ).
        return "RETURNER", changes

    if changes:
        return "MOVER", changes

    return "UNCHANGED", {}


def _tracked_changes(
    previous_user: Dict[str, str],
    current_user: Dict[str, str],
) -> Dict[str, Dict[str, str]]:
    return {
        field: {
            "before": previous_user.get(field, ""),
            "after": current_user.get(field, ""),
        }
        for field in TRACKED_MOVER_FIELDS
        if previous_user.get(field, "") != current_user.get(field, "")
    }


def classify_all_users(
    current_users: List[Dict[str, str]],
    previous_users_by_id: Dict[str, Dict[str, str]],
) -> List[Dict[str, Any]]:
    results = []

    for current_user in current_users:
        employee_id = current_user["employee_id"]
        previous_user = previous_users_by_id.get(employee_id)

        event_type, changes = classify_user(
            current_user=current_user,
            previous_user=previous_user,
        )

        results.append(
            {
                "event_type": event_type,
                "employee_id": employee_id,
                "email": current_user["email"],
                "current_user": current_user,
                "previous_user": previous_user,
                "changes": changes,
            }
        )

    return results


def save_snapshot(
    current_users: List[Dict[str, str]],
    state_file: Path = STATE_FILE,
) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)

    with state_file.open(mode="w", encoding="utf-8") as file:
        json.dump(current_users, file, indent=2)