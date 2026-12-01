# Identity Lifecycle Automation

Portfolio-ready Joiner-Mover-Leaver (JML) automation in Python, modelled on how identity governance (IGA) tools such as SailPoint work. It runs safely on your machine with mock data only.

## Overview

This project demonstrates a safe IAM lifecycle workflow that:

- Aggregates identities from an HR file (the authoritative source)
- Correlates mock Active Directory accounts to HR identities and flags orphan accounts
- Classifies identities as Joiners, Movers, Leavers, Leave of absence, Returners, or Unchanged
- Maps department and role to approved RBAC access
- Reconciles actual mock AD group memberships against the access policy requires
- Supports `DRY_RUN` (plan only) and `APPLY_MOCK` (write to mock AD with backup and rollback)
- Writes structured JSONL audit logs for every decision

This project is intentionally scoped for portfolio work and does **not** connect to any real Active Directory, Microsoft Entra ID, AWS, or production system.

## Quick Start

Requires Python 3.8+ and no third-party packages.

```bash
git clone https://github.com/Bharatttt/Identity-lifecycle-automation.git
cd Identity-lifecycle-automation
python src/cli.py
```

On the first run, the demo data is copied from `seed/` automatically. Then:

1. Choose **1** (dry-run) to see the provisioning plan.
2. Choose **2** (apply) to write the changes to the mock AD.
3. Choose **1** again. Everyone is now `UNCHANGED` and there are 0 actions, because the run is idempotent.
4. Choose **5** to reset the demo data and replay it.

## Features

- Joiner-Mover-Leaver lifecycle classification against a saved HR snapshot
- Lifecycle states: on leave → account **suspended** (sign-in off, access kept); back from leave or rehired → account **re-enabled** and access re-checked
- Correlation by `employee_id`, with an orphan account report
- RBAC-based access planning, where unmapped departments or roles are blocked
- Reconciliation against **actual** directory state, not the previous HR role
- Managed-group protection: groups outside the registry are never removed
- Joiners are correlated first, so an existing account is never created twice
- Safe mock apply mode with timestamped backup and automatic rollback
- Structured JSONL audit logging
- Menu-driven CLI, including a demo reset
- Unit tests for reconciliation, apply, rollback, orphans, idempotency, and fresh-clone setup

## How It Works

```text
data/hr_users.csv ──► read_hr_data.py    aggregate the authoritative source (HR)
seed/ → state/    ──► lifecycle.py       compare with last snapshot → JOINER / MOVER / LEAVER /
                                         LEAVE_OF_ABSENCE / RETURNER / UNCHANGED
mock_data/        ──► correlation.py     link AD accounts to HR identities, flag orphans
config/rbac_*.json──► rbac.py            department + role → required groups
                      action_planner.py  required vs actual groups → ADD / REMOVE / DISABLE plan
                      run_lifecycle.py   DRY_RUN: print + log | APPLY_MOCK: backup → write → rollback on failure
                      audit_logger.py    every decision → logs/jml_audit.jsonl
                      cli.py             menu that runs all of the above
```

## Project Layout

- `data/hr_users.csv`: HR source of truth (authoritative source)
- `config/rbac_mapping.json`: department and role-based access policy
- `seed/ad_directory.json`: clean starting mock AD directory (committed)
- `seed/previous_hr_snapshot.json`: clean starting HR snapshot (committed)
- `mock_data/ad_directory.json`: runtime copy of the mock AD (gitignored, created from seed)
- `state/previous_hr_snapshot.json`: runtime HR snapshot, saved after each clean apply (gitignored)
- `src/read_hr_data.py`: aggregates and validates HR data
- `src/correlation.py`: correlates accounts and finds orphan accounts
- `src/lifecycle.py`: classifies identities
- `src/rbac.py`: resolves required groups and the managed-group registry
- `src/action_planner.py`: builds lifecycle actions (the provisioning plan)
- `src/mock_ad_connector.py`: reads and updates the mock AD
- `src/audit_logger.py`: writes JSONL audit events
- `src/run_lifecycle.py`: runs the lifecycle workflow
- `src/demo_state.py`: creates and resets demo data from `seed/`
- `src/cli.py`: menu-driven CLI
- `src/demo_*.py`: small lookup scripts for exploring the mock AD and RBAC

## SailPoint / IGA Concepts in This Project

| This project | SailPoint (IdentityIQ / Identity Security Cloud) term |
|---|---|
| `data/hr_users.csv` | Authoritative source |
| `aggregate_hr_source()` | Aggregation |
| `mock_data/ad_directory.json` | Source / application (target system) |
| Match by `employee_id` in `correlation.py` | Correlation |
| AD account with no HR record | Uncorrelated (orphan) account |
| AD groups such as `GG-Finance` | Entitlements |
| `rbac_mapping.json` department + role bundles | Roles / access profiles |
| HR status `active` / `leave` / `terminated` → AD `account_state` `ACTIVE` / `SUSPENDED` / `DISABLED` | Lifecycle states |
| Action list from `action_planner.py` | Provisioning plan |
| Managed-group registry | Entitlements governed by the IGA tool |
| JSONL audit log | Audit events |

## Demo Scenario

The seed data is designed so that one dry-run shows every case:

| Employee | Case | What happens |
|---|---|---|
| E1001 Aarav Sharma | Unchanged | No action |
| E1002 Meera Iyer | Mover: Finance Financial Analyst → Engineering QA Engineer | Adds `GG-Engineering`, `GG-QA-Engineers`, `GG-Test-Environment`; removes `GG-Finance`, `GG-Finance-Analysts`, `GG-Finance-Reporting`; **keeps the unmanaged `GG-Shadow-Access`** |
| E1003 Rohan Das | Leaver, with no AD account | `DISABLE_USER [NOT_FOUND]`, cleanup `[SKIPPED]`, reported honestly instead of faking success |
| E1004 Ananya Rao | Joiner | Creates the account and adds the Finance groups |
| E1005 Kavya Nair | Leave of absence (active → leave) | `SUSPEND_USER`: sign-in off, **all groups kept** for her return |
| E1006 Vikram Singh | Returner (leave → active) | `ENABLE_USER`, then access re-checked against policy (unchanged role, so no group changes) |
| E0950 Old Contractor | Orphan account (in AD, not in HR) | Flagged for review and left unchanged |

Dry-run summary: 1 joiner, 1 mover, 1 leaver, 1 on leave, 1 returner, 1 unchanged, 1 orphan, 30 actions (28 planned, 1 skipped, 1 not found).

## Operating Modes

### `DRY_RUN`

- Prints the provisioning plan
- Writes audit events
- Does not modify the mock AD or any real system

### `APPLY_MOCK`

- Writes only to `mock_data/ad_directory.json`
- Creates a timestamped backup before the first write
- Restores the backup automatically if a mock write fails, and stops the run
- Applies only mock Active Directory actions
- Leaves Microsoft Entra ID actions as `SKIPPED`
- Saves the HR snapshot only after a run with no failures, so the next run sees the new baseline

## Lifecycle States

| HR status change | Event | What happens in AD | Why |
|---|---|---|---|
| (new) → `active` | `JOINER` | Create account, add policy groups | New hire |
| (new) → `leave` | `JOINER` | Create account, add groups, then suspend | Hired but starts on leave |
| `active` → `leave` | `LEAVE_OF_ABSENCE` | Suspend: disable sign-in, **keep groups** | They are coming back, so access is not removed |
| `leave` → `active` | `RETURNER` | Enable, update attributes if changed, reconcile groups | Role may have changed while away |
| `terminated` → `active` | `RETURNER` | Same as above (rehire) | Old account is reused, access re-checked |
| any → `terminated` | `LEAVER` | Disable, remove managed groups | Least privilege |
| no change | `UNCHANGED` | Nothing | Idempotent re-runs |

Suspended and disabled accounts both have `enabled: false`. The `account_state` field (`SUSPENDED` vs `DISABLED`) records why, so an auditor can tell "on leave" apart from "left the company".

## Managed Group Registry

The managed AD group registry is built from the AD group names in `config/rbac_mapping.json`:

- Each department's default AD groups
- Each role's AD groups

Only groups in this registry can be removed. Any other group (for example `GG-Shadow-Access`) is treated as unmanaged and left untouched.

## Audit Log

Each line in `logs/jml_audit.jsonl` includes `timestamp_utc`, `run_id`, `event_type`, `employee_id`, `email`, `action`, `target_system`, `status`, `mode`, and non-secret `details`.

Statuses: `PLANNED`, `APPLIED`, `SKIPPED`, `NOT_FOUND`, `BLOCKED`, `FAILED`, `ROLLED_BACK`, `FLAGGED`.

## Testing

```bash
python -m unittest discover -s tests -p "test_*.py"
```

Tests use temporary copies of `seed/`, so they never change your local demo data.

## Limitations

- Active Directory integration is mock-based only
- Microsoft Entra ID actions are placeholder planning only, and the Entra mover plan is still based on the previous HR role rather than actual Entra state
- The managed-group registry is global, so a mover loses managed groups from any department they no longer belong to
- A department or role change recorded while someone is on leave is applied when they return, not during the leave
- No real directory or cloud changes are performed

## Roadmap

- Restructure policy into roles → access profiles → entitlements
- Manager access-review (certification) campaign
- Separation-of-duties (SoD) policy checks
- SCIM 2.0 API so IGA tools (SailPoint, Okta, Entra ID) could provision into the app
- Entra ID read-only integration via Microsoft Graph

## License

This project is licensed under the MIT License.
