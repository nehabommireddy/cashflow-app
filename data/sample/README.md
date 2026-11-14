# Sample CSV data

Fictional business: **Juniper Design Studio**, a small design consultancy. This folder represents one business, using the columns in `SCHEMA.md`. All names and records are synthetic.

Snapshot: **October 31, 2026, end of day**, in local time. History covers May–October 2026; scheduled transactions extend into November. The existing JSON fixtures are separate examples and do not describe this business.

| File | Rows | Contents |
| --- | --- | --- |
| `transactions.csv` | 83 | 81 completed movements and 2 scheduled movements |
| `invoices.csv` | 30 | Customer invoices and supplier bills, including paid, partly paid, overdue, and not-yet-due items |
| `accounts.csv` | 3 | Operating, tax reserve, and savings balances at the snapshot time |

Balances reconcile from May 1 opening balances of USD 12,000 operating, USD 5,000 tax reserve, and USD 7,500 savings, plus completed transactions. Scheduled movements are excluded from balances.

## Cases to exercise during processing

- Northstar generally pays on time; Cedar & Finch repeatedly pays late. Cedar's October invoice remains unpaid and overdue at the snapshot. Do not interpret the absence of a payment as a known future payment date.
- Maple's packaging invoice has two payments; one other payment settles two Maple invoices. Orbit has paid half of its invoice and scheduled the remainder. Match amounts at the allocation level rather than assuming one transaction per invoice.
- The scheduled Orbit payment and its outstanding invoice describe the same obligation: forecast the remainder once. Scheduled payments do not establish that an invoice is paid.
- Rent and contractor bills already have completed payments. Recurring estimates must not duplicate those bills or any scheduled payments.
- Internal transfers appear twice, with opposite signs and the studio itself as counterparty. They net to zero across included accounts, but affect each account separately. Transfer references are in descriptions; the schema has no explicit transfer link.
- Purchases, a partial merchant refund, owner draws, bank fees, interest, and tax payments lack corresponding invoices in this sample. Not all transactions represent invoice payments or operating revenue.
- One outstanding supplier bill has a blank account. Do not invent an account assignment while importing it.

## Integration considerations

The current forecast engine expects JSON with derived payment statuses, recurring schedules, and a starting balance. These CSVs require a processing layer before engine use. Only completed transactions establish historical settlement; account balances already include completed history through the snapshot.

The schema cannot distinguish restricted reserves from spendable cash using structured fields. Account names provide context, but a later account policy is needed before recommending tax-reserve spending. Counterparty IDs and precise posting times are deliberately supplied here; actual bank exports may require party resolution and may provide dates only. The scheduled rows assume a combined actual/planned upload rather than a bank statement alone.

These are deterministic functional fixtures, with short payment histories and simplified amounts and schedules. They are not sufficient to train or assess a general late-payment model. A future upload workflow will also need stable transaction IDs and a rule for replacing snapshots without duplicating rows.
