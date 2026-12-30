# Billing

Late fees and reminders for invoices, in `packages/billing`. Amounts are whole cents.

- Run the tests with `PYTHONPATH=packages/billing/src python3 -m unittest discover -s packages/billing/tests`. `.amp.toml` runs the same command as a check.
- Only the standard library: there is nothing to install.
- A test says in its name what a caller sees.
