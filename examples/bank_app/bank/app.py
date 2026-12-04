"""Flask routes for the bank API."""

from flask import Flask, jsonify, request

from bank.accounts import InsufficientFunds, deposit, open_account, withdraw


def create_app():
    """Build the Flask app with an in-memory account store."""
    app = Flask(__name__)
    store = {}

    @app.post("/accounts")
    def create_account():
        """Open an account: body {"owner": "Ann"} -> 201 {"id": 1, ...}."""
        data = request.get_json(silent=True) or {}
        try:
            account_id = open_account(store, data.get("owner", ""))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        return jsonify(store[account_id]), 201

    @app.get("/accounts/<int:account_id>")
    def get_account(account_id):
        """Return one account, or 404 if it doesn't exist."""
        if account_id not in store:
            return jsonify(error="not found"), 404
        return jsonify(store[account_id])

    @app.post("/accounts/<int:account_id>/deposit")
    def deposit_route(account_id):
        """Deposit money: body {"amount": 50}."""
        if account_id not in store:
            return jsonify(error="not found"), 404
        amount = (request.get_json(silent=True) or {}).get("amount", 0)
        try:
            balance = deposit(store, account_id, amount)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        return jsonify(balance=balance)

    @app.post("/accounts/<int:account_id>/withdraw")
    def withdraw_route(account_id):
        """Withdraw money: body {"amount": 20}."""
        if account_id not in store:
            return jsonify(error="not found"), 404
        amount = (request.get_json(silent=True) or {}).get("amount", 0)
        try:
            balance = withdraw(store, account_id, amount)
        except (ValueError, InsufficientFunds) as e:
            return jsonify(error=str(e)), 400
        return jsonify(balance=balance)

    return app
