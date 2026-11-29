# Construction Requests / Purchase

Odoo 19 bridge between `construction_requests` and Purchase / Accounting.

## Features

- Links a purchase order, a vendor bill and a payment to the approved material request they answer.
- Product category ("Type of Material") and sector on orders and payments.
- Purchase agreement (blanket order) linked to a project, a framework subcontract and a scope of work; payment certificates claim against the agreement.
- `auto_install` when requests, purchase and accounting are present.

## Dependencies

- `construction_requests` (in this repository)
- `construction_requests_subcontract` (in this repository)
- Odoo 19: `purchase`, `purchase_requisition`, `account`

## Installation

1. Put this repository on your Odoo 19 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Requests / Purchase**.

## License

LGPL-3
