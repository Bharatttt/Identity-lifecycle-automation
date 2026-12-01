"""Correlation: link directory accounts to HR identities.

SailPoint term: after aggregating accounts from a source, correlation matches
each account to an identity. Here the correlation key is employee_id.

- correlated:     account has a matching HR identity
- uncorrelated:   account exists in the directory but NOT in HR
                  (an "orphan account" - a classic audit finding)
- no_account:     HR identity has no directory account yet
"""

from typing import Any, Dict, List

from mock_ad_connector import MockActiveDirectoryConnector


def correlate_accounts(
    hr_users: List[Dict[str, str]],
    connector: MockActiveDirectoryConnector,
) -> Dict[str, List[Dict[str, Any]]]:
    hr_ids = {user["employee_id"] for user in hr_users}
    account_ids = {account["employee_id"] for account in connector.directory["users"]}

    correlated = [
        account for account in connector.directory["users"]
        if account["employee_id"] in hr_ids
    ]
    uncorrelated = [
        account for account in connector.directory["users"]
        if account["employee_id"] not in hr_ids
    ]
    no_account = [
        user for user in hr_users
        if user["employee_id"] not in account_ids
    ]

    return {
        "correlated": correlated,
        "uncorrelated": uncorrelated,
        "no_account": no_account,
    }
