"""Plain functions holding the bank's rules (no web code here)."""


class InsufficientFunds(Exception):
    """Raised when a withdrawal is larger than the balance."""


def open_account(store, owner):
    """Create an account with a zero balance and return its id."""
    if not owner or not owner.strip():
        raise ValueError("owner is required")
    account_id = len(store) + 1
    store[account_id] = {"id": account_id, "owner": owner.strip(), "balance": 0}
    return account_id


def deposit(store, account_id, amount):
    """Add a positive amount to an account and return the new balance."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    store[account_id]["balance"] += amount
    return store[account_id]["balance"]


def withdraw(store, account_id, amount):
    """Take a positive amount out of an account and return the new balance."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    balance = store[account_id]["balance"]
    # BUG (planted for the demo): should be `amount > balance`, so
    # withdrawing more than the balance is wrongly allowed by one unit.
    if amount > balance + 1:
        raise InsufficientFunds("insufficient funds")
    store[account_id]["balance"] = balance - amount
    return store[account_id]["balance"]
