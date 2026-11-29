# Construction Requests / Payroll

Odoo 19 bridge between `construction_requests` and `construction_payroll`: what an approved leave, advance or resignation request produces.

## Features

- Leave, ticket, advance and resignation fields on the request.
- Approved annual / emergency leave creates the leave allowance and ticket.
- Approved advance creates the advance with its installments scheduled; the advance is submitted with the request form signed by the employee (printable PDF, signed copy uploaded back).
- Notice of resigning (with a thirty day notice check) opens the final settlement.
- Approval e-mails to accounts: sender is the approver (or the company), recipient is the company e-mail; edit the mail templates to add recipients.
- Advance and resignation PDF reports.
- `auto_install`: appears by itself when both sides are installed.
- An advance marked Paid Separately is deducted from no salary: its installments are ticked paid on the advance as the money comes back, and what is owed still shows on the employee and at the final settlement.

## Dependencies

- `construction_requests` (in this repository)
- `construction_payroll` (in this repository), which needs **Odoo Enterprise** `hr_payroll`

## Installation

1. Put this repository on your Odoo 19 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Requests / Payroll**.

## License

LGPL-3
