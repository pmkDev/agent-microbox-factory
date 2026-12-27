# Shop: instructions for coding agents

- Amounts of money are whole cents in an `int`. Never a `float`, not even for a moment.
- Never write personal data of a customer (name, email, address) to a log. Log the customer's id.
- A bug fix comes with a test that fails without it.
- No new dependency without a reason in the pull request.
