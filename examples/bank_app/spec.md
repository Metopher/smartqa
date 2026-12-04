# Bank API requirements

REQ-1: POST /accounts with an owner name creates an account with balance 0 and returns 201.
REQ-2: Creating an account without an owner name is rejected with 400.
REQ-3: GET /accounts/<id> for an unknown account returns 404.
REQ-4: A deposit of a positive amount increases the balance by that amount.
REQ-5: A deposit of zero or a negative amount is rejected with 400.
REQ-6: A withdrawal larger than the balance is rejected with 400 and the balance is unchanged.
REQ-7: The system should be fast and pleasant to use.
