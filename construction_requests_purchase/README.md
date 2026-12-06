# Construction Requests / Purchase

Odoo 19 bridge between `construction_requests` and Purchase / Accounting.

## Features

- Product category ("Type of Material") and sector on orders and payments.
- Purchase agreement (blanket order) linked to a project, a framework subcontract and a scope of work; payment certificates claim against the agreement.
- A subcontract raises its purchase order once, one line per item at its rate, ordering only what is still to come.
- An approved site payment certificate makes its own draft vendor bill from that order, dated with the subcontractor's tax invoice date; materials issued to the subcontractor come off it as a credit.
- The order and the bill are made without chatter messages, notifications or e-mails.
- The order delivers to the site store of the contract's project when it has one.
- A contract shows what is committed, certified net, billed, paid, left to pay and certified but not billed; a credit note reversing one of its bills is netted against that bill.
- An approved payment certificate can be cancelled with a reason by the project's manager or a subcontracts administrator: its draft bills are cancelled, a posted bill must first be credited in full, the work it received is taken back and the materials it deducted are released.
- `auto_install` when requests, purchase and accounting are present.

## Dependencies

- `construction_requests` (in this repository)
- `construction_requests_subcontract` (in this repository)
- Odoo 19: `purchase`, `purchase_requisition`, `project_purchase`, `account`

## Installation

1. Put this repository on your Odoo 19 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Requests / Purchase**.

## License

LGPL-3
