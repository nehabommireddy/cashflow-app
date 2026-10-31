# Cash Flow Dataset Schema

Dataset definitions for forecasting cash flow for freelancers and small businesses. Each type of dataset will have a different structure with specific column headers and example rows.

Each dataset type is stored in a separate CSV file within a folder identified by the business ID, for example `data/biz_001/transactions.csv`, `data/biz_001/invoices.csv`, and `data/biz_001/accounts.csv`.

Within each business, the same account or counterparty must use the same `account_id` or `counterparty_id` across all CSV files. Blank optional values are represented by empty CSV fields.

## Transactions

Each business has its own `transactions.csv`, containing completed money movements and known scheduled payments or receipts. The file is a snapshot of information at upload time and does not update automatically. Scheduled transactions are planned movements, distinct from pending bank transactions.

| Column | Description |
| --- | --- |
| `transaction_id` | Unique transaction identifier. |
| `account_id` | Required identifier of the account actually affected (`completed`) or planned to be affected (`scheduled`), using the same account IDs as invoices. |
| `counterparty_id` | Required identifier for the other party, consistent across transactions and invoices involving that party. |
| `counterparty_name` | Name of the customer, supplier, or other party identified by `counterparty_id`. |
| `status` | `completed` for posted money movements or `scheduled` for known planned payments or receipts. |
| `transaction_datetime` | Actual local posting date and time (`YYYY-MM-DD HH:MM:SS`); required for completed transactions and blank for scheduled transactions. |
| `scheduled_datetime` | Planned local date and time (`YYYY-MM-DD HH:MM:SS`); required for scheduled transactions. Optional for completed transactions when the original scheduled time is known. |
| `amount` | Decimal amount: positive for money in, negative for money out. |
| `currency` | Three-letter currency code, such as `USD`. |
| `description` | Text describing the transaction. |

Example rows for one business:

| transaction_id | account_id | counterparty_id | counterparty_name | status | transaction_datetime | scheduled_datetime | amount | currency | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| txn_001 | acct_001 | party_001 | Northstar Labs | completed | 2026-10-15 10:30:00 | | 2500.00 | USD | Payment from Northstar Labs |
| txn_002 | acct_001 | party_002 | Harbor Workspace | completed | 2026-10-16 09:15:00 | 2026-10-16 09:00:00 | -800.00 | USD | October workspace rent |
| txn_003 | acct_001 | party_001 | Northstar Labs | completed | 2026-10-28 14:45:00 | | 1200.00 | USD | Payment from Northstar Labs for additional design work |
| txn_004 | acct_001 | party_003 | Alex Morgan | scheduled | | 2026-11-05 09:00:00 | -1500.00 | USD | Scheduled contractor payment |

## Invoices

Each business has its own `invoices.csv`, containing finalized, issued customer invoices and supplier bills, both paid and unpaid. Each row represents a request for payment. Payment status and payment dates are derived from linked completed transactions; scheduled transactions do not establish payment. Drafts are excluded.

| Column | Description |
| --- | --- |
| `invoice_id` | Unique invoice identifier. |
| `account_id` | Optional identifier of the business's planned receiving account (`receivable`) or paying account (`payable`), using the same account IDs as transactions. Blank if undecided; the actual account used is recorded in the payment transaction. |
| `counterparty_id` | Required identifier for the other party, consistent with transactions involving that party. |
| `counterparty_name` | Name of the customer, supplier, or other party identified by `counterparty_id`. |
| `direction` | `receivable` for money owed to the business; `payable` for money the business owes. |
| `issue_date` | Date the invoice was issued (`YYYY-MM-DD`). |
| `due_date` | Agreed payment deadline (`YYYY-MM-DD`). |
| `amount` | Total invoice amount as a positive decimal. |
| `currency` | Three-letter currency code, such as `USD`. |
| `description` | Text describing what the invoice covers. |

Example rows for one business:

| invoice_id | account_id | counterparty_id | counterparty_name | direction | issue_date | due_date | amount | currency | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| inv_001 | acct_001 | party_001 | Northstar Labs | receivable | 2026-10-01 | 2026-10-15 | 2500.00 | USD | Design services for Northstar Labs |
| inv_002 | acct_001 | party_002 | Harbor Workspace | payable | 2026-10-01 | 2026-10-16 | 800.00 | USD | October workspace rent |
| inv_003 | acct_001 | party_001 | Northstar Labs | receivable | 2026-10-20 | 2026-10-28 | 1200.00 | USD | Additional design work for Northstar Labs |
| inv_004 | | party_002 | Harbor Workspace | payable | 2026-11-01 | 2026-11-16 | 800.00 | USD | November workspace rent; paying account undecided |

## Accounts

Each business has its own `accounts.csv`, containing one row per account with its posted balance at a specified time. These balances provide the starting cash for forecasts; transactions already included in a balance must not be counted again.

| Column | Description |
| --- | --- |
| `account_id` | Unique account identifier, consistent with transactions and invoices referencing that account. |
| `account_name` | Human-readable name of the account. |
| `balance` | Posted account balance as a decimal at `balance_datetime`. |
| `currency` | Three-letter currency code, such as `USD`. |
| `balance_datetime` | Local date and time when the balance was measured (`YYYY-MM-DD HH:MM:SS`). |

Example rows for one business:

| account_id | account_name | balance | currency | balance_datetime |
| --- | --- | --- | --- | --- |
| acct_001 | Operating Account | 8500.00 | USD | 2026-10-31 23:59:59 |
| acct_002 | Tax Reserve | 3000.00 | USD | 2026-10-31 23:59:59 |
| acct_003 | Business Savings | 5000.00 | USD | 2026-10-31 23:59:59 |
