import json
import shutil
from contextlib import redirect_stdout
from io import StringIO
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"

if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from action_planner import build_action_plan
from lifecycle import classify_user
from demo_state import SEED_AD_FILE, SEED_SNAPSHOT_FILE
from mock_ad_connector import MockActiveDirectoryConnector
from rbac import load_rbac_mapping
from run_lifecycle import APPLY_MOCK_MODE, DRY_RUN_MODE, run_lifecycle


def copy_seed_snapshot(temp_root: Path) -> Path:
    """Tests never touch the real state/ folder: they use a temp copy of the seed."""
    state_file = temp_root / "previous_hr_snapshot.json"
    shutil.copy2(SEED_SNAPSHOT_FILE, state_file)
    return state_file


class GroupReconciliationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mapping = load_rbac_mapping()
        self.base_connector = MockActiveDirectoryConnector(directory_file=SEED_AD_FILE)

    def test_mover_uses_actual_mock_ad_memberships_and_keeps_unmanaged_groups(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory_path = Path(temp_dir) / "ad_directory.json"

            with SEED_AD_FILE.open(
                mode="r",
                encoding="utf-8",
            ) as source_file:
                directory = json.load(source_file)

            for user in directory["users"]:
                if user["employee_id"] == "E1002":
                    user["groups"] = [
                        "GG-All-Employees",
                        "GG-Finance",
                        "GG-Finance-Analysts",
                        "GG-Finance-Reporting",
                        "GG-Sales",
                        "GG-Shadow-Access",
                    ]

            with directory_path.open(mode="w", encoding="utf-8") as target_file:
                json.dump(directory, target_file, indent=2)

            connector = MockActiveDirectoryConnector(directory_file=directory_path)
            event = {
                "event_type": "MOVER",
                "employee_id": "E1002",
                "email": "meera.iyer@example.com",
                "current_user": {
                    "employee_id": "E1002",
                    "department": "Engineering",
                    "role": "QA Engineer",
                    "email": "meera.iyer@example.com",
                    "status": "active",
                },
                "previous_user": {
                    "employee_id": "E1002",
                    "department": "Finance",
                    "role": "Financial Analyst",
                    "email": "meera.iyer@example.com",
                    "status": "active",
                },
                "changes": {
                    "department": {"before": "Finance", "after": "Engineering"},
                    "role": {"before": "Financial Analyst", "after": "QA Engineer"},
                },
            }

            actions = build_action_plan(event, self.mapping, connector=connector)
            ad_actions = [
                action for action in actions
                if action["target_system"] == "ACTIVE_DIRECTORY"
            ]

            self.assertEqual(ad_actions[0]["action"], "UPDATE_USER_ATTRIBUTES")
            self.assertEqual(
                [action["group"] for action in ad_actions if action["action"] == "ADD_GROUP_MEMBERSHIP"],
                ["GG-Engineering", "GG-QA-Engineers", "GG-Test-Environment"],
            )
            self.assertEqual(
                [action["group"] for action in ad_actions if action["action"] == "REMOVE_GROUP_MEMBERSHIP"],
                ["GG-Finance", "GG-Finance-Analysts", "GG-Finance-Reporting", "GG-Sales"],
            )
            self.assertNotIn(
                "GG-Shadow-Access",
                [action.get("group") for action in ad_actions if action.get("group")],
            )

    def test_leaver_missing_mock_ad_account_is_not_found_or_skipped(self):
        event = {
            "event_type": "LEAVER",
            "employee_id": "E9999",
            "email": "missing.person@example.com",
            "current_user": {
                "employee_id": "E9999",
                "department": "Finance",
                "role": "Financial Analyst",
                "email": "missing.person@example.com",
                "status": "terminated",
            },
            "previous_user": None,
            "changes": {},
        }

        actions = build_action_plan(event, self.mapping, connector=self.base_connector)

        self.assertEqual(actions[0]["status"], "NOT_FOUND")
        self.assertEqual(actions[1]["status"], "SKIPPED")

    def test_apply_mock_moves_e1002_and_preserves_unmanaged_groups(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "ad_directory.json"
            backup_root = temp_root / "backups"
            audit_log_file = temp_root / "jml_audit.jsonl"

            with SEED_AD_FILE.open(
                mode="r",
                encoding="utf-8",
            ) as source_file:
                directory = json.load(source_file)

            for user in directory["users"]:
                if user["employee_id"] == "E1002":
                    user["groups"].append("GG-Shadow-Access")

            with directory_path.open(mode="w", encoding="utf-8") as target_file:
                json.dump(directory, target_file, indent=2)

            with redirect_stdout(StringIO()):
                run_lifecycle(
                    mode=APPLY_MOCK_MODE,
                    directory_file=directory_path,
                    audit_log_file=audit_log_file,
                    backup_root=backup_root,
                    state_file=copy_seed_snapshot(temp_root),
                )

            with directory_path.open(mode="r", encoding="utf-8") as result_file:
                result = json.load(result_file)

            e1002 = next(user for user in result["users"] if user["employee_id"] == "E1002")

            self.assertTrue(e1002["enabled"])
            self.assertEqual(e1002["department"], "Engineering")
            self.assertEqual(e1002["title"], "QA Engineer")
            self.assertIn("GG-Engineering", e1002["groups"])
            self.assertIn("GG-QA-Engineers", e1002["groups"])
            self.assertIn("GG-Test-Environment", e1002["groups"])
            self.assertIn("GG-Shadow-Access", e1002["groups"])
            self.assertNotIn("GG-Finance", e1002["groups"])
            self.assertNotIn("GG-Finance-Analysts", e1002["groups"])
            self.assertNotIn("GG-Finance-Reporting", e1002["groups"])

    def test_apply_mock_disables_leaver_account(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "ad_directory.json"
            backup_root = temp_root / "backups"
            audit_log_file = temp_root / "jml_audit.jsonl"

            with SEED_AD_FILE.open(
                mode="r",
                encoding="utf-8",
            ) as source_file:
                directory = json.load(source_file)

            directory["users"].append(
                {
                    "employee_id": "E1003",
                    "sam_account_name": "test.rohan",
                    "user_principal_name": "test.rohan@lab.example.local",
                    "display_name": "Rohan Das (Test)",
                    "email": "test.rohan@lab.example.local",
                    "department": "Sales",
                    "title": "Account Executive",
                    "enabled": True,
                    "groups": [
                        "GG-All-Employees",
                        "GG-Sales",
                        "GG-Sales-Account-Executives",
                        "GG-CRM-Users",
                        "GG-Shadow-Access",
                    ],
                }
            )

            with directory_path.open(mode="w", encoding="utf-8") as target_file:
                json.dump(directory, target_file, indent=2)

            with redirect_stdout(StringIO()):
                run_lifecycle(
                    mode=APPLY_MOCK_MODE,
                    directory_file=directory_path,
                    audit_log_file=audit_log_file,
                    backup_root=backup_root,
                    state_file=copy_seed_snapshot(temp_root),
                )

            with directory_path.open(mode="r", encoding="utf-8") as result_file:
                result = json.load(result_file)

            e1003 = next(user for user in result["users"] if user["employee_id"] == "E1003")

            self.assertFalse(e1003["enabled"])
            self.assertIn("GG-Shadow-Access", e1003["groups"])
            self.assertNotIn("GG-Sales", e1003["groups"])
            self.assertNotIn("GG-Sales-Account-Executives", e1003["groups"])
            self.assertNotIn("GG-CRM-Users", e1003["groups"])

    def test_apply_mock_rolls_back_on_simulated_failure(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "ad_directory.json"
            backup_root = temp_root / "backups"
            audit_log_file = temp_root / "jml_audit.jsonl"

            with SEED_AD_FILE.open(
                mode="r",
                encoding="utf-8",
            ) as source_file:
                original_directory = json.load(source_file)

            with directory_path.open(mode="w", encoding="utf-8") as target_file:
                json.dump(original_directory, target_file, indent=2)

            original_copy = json.loads(json.dumps(original_directory))

            def failing_add_group_membership(self, employee_id, group_name):
                if group_name == "GG-QA-Engineers":
                    raise RuntimeError("simulated write failure")

                return original_add_group_membership(self, employee_id, group_name)

            original_add_group_membership = MockActiveDirectoryConnector.add_group_membership

            with patch.object(
                MockActiveDirectoryConnector,
                "add_group_membership",
                failing_add_group_membership,
            ):
                with redirect_stdout(StringIO()):
                    run_lifecycle(
                        mode=APPLY_MOCK_MODE,
                        directory_file=directory_path,
                        audit_log_file=audit_log_file,
                        backup_root=backup_root,
                        state_file=copy_seed_snapshot(temp_root),
                    )

            with directory_path.open(mode="r", encoding="utf-8") as result_file:
                restored_directory = json.load(result_file)

            self.assertEqual(restored_directory, original_copy)

            with audit_log_file.open(mode="r", encoding="utf-8") as audit_file:
                audit_log = audit_file.read()

            self.assertIn('"status": "FAILED"', audit_log)
            self.assertIn('"status": "ROLLED_BACK"', audit_log)

    def test_joiner_with_existing_account_is_not_created_twice(self):
        event = {
            "event_type": "JOINER",
            "employee_id": "E1001",
            "email": "aarav.sharma@example.com",
            "current_user": {
                "employee_id": "E1001",
                "department": "Engineering",
                "role": "Software Engineer",
                "email": "aarav.sharma@example.com",
                "status": "active",
            },
            "previous_user": None,
            "changes": {},
        }

        actions = build_action_plan(event, self.mapping, connector=self.base_connector)
        ad_actions = [a for a in actions if a["target_system"] == "ACTIVE_DIRECTORY"]

        self.assertEqual(ad_actions[0]["action"], "CREATE_USER")
        self.assertEqual(ad_actions[0]["status"], "SKIPPED")
        # E1001 already has all the right groups, so nothing else to do in AD.
        self.assertEqual(len(ad_actions), 1)

    def test_orphan_account_is_flagged_and_left_untouched(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "ad_directory.json"
            audit_log_file = temp_root / "jml_audit.jsonl"
            shutil.copy2(SEED_AD_FILE, directory_path)

            with redirect_stdout(StringIO()):
                result = run_lifecycle(
                    mode=APPLY_MOCK_MODE,
                    directory_file=directory_path,
                    audit_log_file=audit_log_file,
                    backup_root=temp_root / "backups",
                    state_file=copy_seed_snapshot(temp_root),
                )

            self.assertEqual(result["orphan_accounts"], ["E0950"])

            with directory_path.open(mode="r", encoding="utf-8") as result_file:
                directory = json.load(result_file)
            orphan = next(u for u in directory["users"] if u["employee_id"] == "E0950")
            self.assertTrue(orphan["enabled"])
            self.assertIn("GG-Sales", orphan["groups"])
            self.assertIn("REVIEW_ORPHAN_ACCOUNT", audit_log_file.read_text(encoding="utf-8"))

    def test_second_run_after_apply_has_nothing_to_change(self):
        """Idempotency: apply once, then a dry-run should find no AD work left."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "ad_directory.json"
            audit_log_file = temp_root / "jml_audit.jsonl"
            state_file = copy_seed_snapshot(temp_root)
            shutil.copy2(SEED_AD_FILE, directory_path)

            common = dict(
                directory_file=directory_path,
                audit_log_file=audit_log_file,
                backup_root=temp_root / "backups",
                state_file=state_file,
            )

            with redirect_stdout(StringIO()):
                first = run_lifecycle(mode=APPLY_MOCK_MODE, **common)
                second = run_lifecycle(mode=DRY_RUN_MODE, **common)

            self.assertEqual(first["event_counts"]["MOVER"], 1)
            self.assertEqual(first["status_counts"]["FAILED"], 0)

            # The snapshot was saved, so nobody is a joiner/mover/leaver anymore.
            self.assertEqual(second["event_counts"]["UNCHANGED"], 6)
            self.assertEqual(second["status_counts"]["PLANNED"], 0)

    def test_fresh_clone_initializes_from_seed_and_detects_mover(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "mock_data" / "ad_directory.json"
            state_file = temp_root / "state" / "previous_hr_snapshot.json"

            with redirect_stdout(StringIO()):
                result = run_lifecycle(
                    mode=DRY_RUN_MODE,
                    directory_file=directory_path,
                    audit_log_file=temp_root / "jml_audit.jsonl",
                    backup_root=temp_root / "backups",
                    state_file=state_file,
                )

            self.assertTrue(directory_path.exists())
            self.assertTrue(state_file.exists())
            self.assertEqual(result["event_counts"]["JOINER"], 1)
            self.assertEqual(result["event_counts"]["MOVER"], 1)
            self.assertEqual(result["event_counts"]["LEAVER"], 1)
            self.assertEqual(result["event_counts"]["UNCHANGED"], 1)

    # ---- Lifecycle states: leave of absence and return ----

    def test_lifecycle_state_transitions_are_classified(self):
        def user(status, role="Software Engineer"):
            return {"employee_id": "E1", "status": status, "department": "Engineering",
                    "role": role, "manager_email": "m@example.com"}

        cases = [
            (user("active"), user("leave"), "LEAVE_OF_ABSENCE"),
            (user("leave"), user("leave"), "UNCHANGED"),
            (user("leave"), user("active"), "RETURNER"),
            (user("terminated"), user("active"), "RETURNER"),  # rehire
            (user("active"), user("terminated"), "LEAVER"),
            (user("terminated"), user("terminated"), "UNCHANGED"),
        ]
        for previous, current, expected in cases:
            event_type, _ = classify_user(current, previous)
            self.assertEqual(
                event_type, expected,
                "{} -> {}".format(previous["status"], current["status"]),
            )

    def test_returner_with_new_role_gets_access_rechecked(self):
        event = {
            "event_type": "RETURNER",
            "employee_id": "E1006",
            "email": "vikram.singh@example.com",
            "current_user": {
                "employee_id": "E1006",
                "department": "Finance",
                "role": "Financial Analyst",
                "email": "vikram.singh@example.com",
                "status": "active",
            },
            "previous_user": None,
            "changes": {"department": {"before": "Sales", "after": "Finance"}},
        }

        actions = build_action_plan(event, self.mapping, connector=self.base_connector)
        ad = [(a["action"], a.get("group")) for a in actions if a["target_system"] == "ACTIVE_DIRECTORY"]

        self.assertEqual(ad[0], ("ENABLE_USER", None))
        self.assertIn(("UPDATE_USER_ATTRIBUTES", None), ad)
        self.assertIn(("ADD_GROUP_MEMBERSHIP", "GG-Finance"), ad)
        self.assertIn(("REMOVE_GROUP_MEMBERSHIP", "GG-Sales"), ad)
        self.assertNotIn(("REMOVE_GROUP_MEMBERSHIP", "GG-All-Employees"), ad)

    def test_joiner_starting_on_leave_is_created_then_suspended(self):
        event = {
            "event_type": "JOINER",
            "employee_id": "E2000",
            "email": "new.person@example.com",
            "current_user": {
                "employee_id": "E2000",
                "department": "Finance",
                "role": "Financial Analyst",
                "email": "new.person@example.com",
                "status": "leave",
            },
            "previous_user": None,
            "changes": {},
        }

        actions = build_action_plan(event, self.mapping, connector=self.base_connector)
        ad_actions = [a["action"] for a in actions if a["target_system"] == "ACTIVE_DIRECTORY"]

        self.assertEqual(ad_actions[0], "CREATE_USER")
        self.assertEqual(ad_actions[-1], "SUSPEND_USER")

    def test_apply_mock_suspends_leave_and_reenables_returner(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            directory_path = temp_root / "ad_directory.json"
            shutil.copy2(SEED_AD_FILE, directory_path)

            with redirect_stdout(StringIO()):
                result = run_lifecycle(
                    mode=APPLY_MOCK_MODE,
                    directory_file=directory_path,
                    audit_log_file=temp_root / "jml_audit.jsonl",
                    backup_root=temp_root / "backups",
                    state_file=copy_seed_snapshot(temp_root),
                )

            self.assertEqual(result["event_counts"]["LEAVE_OF_ABSENCE"], 1)
            self.assertEqual(result["event_counts"]["RETURNER"], 1)

            with directory_path.open(mode="r", encoding="utf-8") as result_file:
                users = {u["employee_id"]: u for u in json.load(result_file)["users"]}

            kavya = users["E1005"]  # on leave: off, but access kept
            self.assertFalse(kavya["enabled"])
            self.assertEqual(kavya["account_state"], "SUSPENDED")
            self.assertIn("GG-Software-Developers", kavya["groups"])

            vikram = users["E1006"]  # back from leave: on again
            self.assertTrue(vikram["enabled"])
            self.assertEqual(vikram["account_state"], "ACTIVE")
            self.assertIn("GG-Sales-Account-Executives", vikram["groups"])


if __name__ == "__main__":
    unittest.main()