# Construction Requests

Odoo 19 module for site and employee requests in a construction company: site payment certificates, variation orders, salary advances and notices of resigning, in one model.

## Features

- One request model with a **type**; four types are provided: site payment certificate, variation order, salary advance and notice of resigning. Material, inspection, certificate and leave requests belong in Odoo Approvals and Time Off.
- Review chain per type: project engineer / coordinator, HR, final approver, with one security group per step.
- Approver set on the project, with the company as fallback; consultant e-mail addresses on the project.
- Numbering per type, or per company, project and type, with editable prefix and counter.
- Kanban dashboard per type with pending counts, calendar and pivot views.
- Signature stored once on the user and printed on reports.
- Revisions (`-R1`, `-R2`) and sending back with a mandatory reason.
- Variation Orders as a request type of their own, numbered per project.
- A request moves only with its buttons: nobody approves their own request by writing its status or reviewers.

## Dependencies

Odoo 19 modules: `base`, `mail`, `hr`, `project`, `stock`. Optional bridges, in this repository:
`construction_requests_payroll`, `construction_requests_purchase`, `construction_store`.

## Installation

1. Put this repository on your Odoo 19 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Requests**.
3. Assign users to the groups under *Requests*, and set a request approver on the company and/or projects.

## License

LGPL-3
