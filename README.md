# Construction ERP for Odoo 19

Odoo 19 modules for a construction contractor, in one repository. They take a job
from the priced bill of quantities, through the programme and the measured progress
on site, to the subcontracts let against it and the payment certificates claimed
under them, and they cover the site requests, the site stores, attendance and payroll
around it. A quantity is entered once and every total, percentage and earned-value
figure is computed from it, so nothing is typed twice.

- **Odoo 19**, branch `19.0`. 15 modules.
- **Community and Enterprise.** Only payroll and the two modules built on it need
  Enterprise (`hr_payroll`).
- **License:** LGPL-3.

## Modules

### Projects, bill of quantities and subcontracts

| Module | What it does | Depends on |
|---|---|---|
| `construction_project` | Construction fields on projects, nested zones and work types, and the close-out: practical completion, handover, defects liability period, final account | `base`, `mail`, `project`, `uom` |
| `construction_boq` | Priced bill of quantities: sections, items, packages, quantity by zone, revisions, variations, the materials each item consumes and material norms | `construction_project`, `construction_requests`, `mail`, `uom`, `product`, `purchase`, `stock` |
| `construction_planning` | Cost-loaded programme with baseline dates and activity logic | `construction_boq`, `mail` |
| `construction_progress` | Measurement sheets, earned value and schedule variance, client interim invoices, advance and retention, the printed Interim Payment Certificate and the month-end revenue accrual | `construction_planning`, `mail`, `account` |
| `construction_subcontract` | Subcontract agreements, items and sectors, retention and advance, rate-only contracts, closing a contract | `base`, `mail`, `project`, `account` |
| `construction_subcontract_boq` | Links subcontract items to bill items to compare sold and bought rates (auto-install) | `construction_subcontract`, `construction_boq` |
| `construction_subcontract_order` | Call-off orders against a subcontract and their purchase orders | `construction_subcontract`, `construction_requests_subcontract`, `purchase`, `construction_project` |
| `construction_progress_planning` | The application: one menu tying all of the above together | the modules above |

### Requests

| Module | What it does | Depends on |
|---|---|---|
| `construction_requests` | Employee and site requests: leave, advance, material, payment and variation orders, with approvals and printable forms | `base`, `mail`, `hr`, `project`, `stock` |
| `construction_requests_subcontract` | Site payment certificates: what a subcontractor claims, against what, with billed %, retention release, advance cap, materials issued and figures locked once approved (auto-install) | `construction_requests`, `construction_subcontract`, `stock_account` |
| `construction_requests_purchase` | The purchase order, vendor bill and payment that answer a material request, and the order and bill of a subcontract and its certificates (auto-install) | `construction_requests`, `construction_requests_subcontract`, `purchase`, `purchase_requisition`, `project_purchase`, `account` |
| `construction_requests_payroll` | What an approved leave, advance or resignation request creates in payroll (auto-install) | `construction_requests`, `construction_payroll` |

### Site stores

| Module | What it does | Depends on |
|---|---|---|
| `construction_store` | The site stores of each project, consumption charged to BOQ items with the site engineer's approval, BOQ cost control and the Progress and Planning dashboard | `construction_boq`, `stock`, `stock_account`, `purchase_stock`, `project`, `project_stock_account`, `project_purchase`, `hr` |

### Attendance and payroll (Enterprise)

| Module | What it does | Depends on |
|---|---|---|
| `construction_payroll` | Attendance-driven payroll for labour and staff: payslips, overtime, project cost split, salary batches, end of service and a dashboard | `hr`, `hr_payroll`, `l10n_ae_hr_payroll`, `project`, `account` |
| `construction_attendance` | Biometric (BioCloud) punch sync, daily worked hours and overtime, device-to-project mapping and a dashboard | `hr_attendance`, `hr_holidays`, `hr_timesheet`, `project`, `construction_payroll` |

## How they depend on each other

An arrow points to the module that is needed. `construction_progress_planning` needs
every project module; only its direct links are drawn.

```mermaid
graph LR
  boq[construction_boq] --> project[construction_project]
  boq --> req[construction_requests]
  planning[construction_planning] --> boq
  progress[construction_progress] --> planning
  sub_boq[construction_subcontract_boq] --> sub[construction_subcontract]
  sub_boq --> boq
  req_sub[construction_requests_subcontract] --> req
  req_sub --> sub
  sub_order[construction_subcontract_order] --> sub
  sub_order --> req_sub
  sub_order --> project
  app[construction_progress_planning] --> progress
  app --> sub_boq
  app --> sub_order
  req_pur[construction_requests_purchase] --> req
  req_pur --> req_sub
  req_pay[construction_requests_payroll] --> req
  req_pay --> payroll[construction_payroll]
  att[construction_attendance] --> payroll
  store[construction_store] --> boq
```

## Install

```bash
git clone -b 19.0 https://github.com/Znad-Odoo-DEV/odoo-construction-suite.git
```

Add the cloned folder to your `addons_path`, update the apps list, then install what
you need:

1. `construction_progress_planning`: the project application; it pulls in its chain.
2. `construction_requests`: its bridges install by themselves once the other side is there.
3. `construction_store`: it needs the bill of quantities.
4. `construction_payroll`, then `construction_attendance` (Enterprise).

Each module's own README covers its settings and groups.

## Upgrading from 1.0.0

Update the modules as usual. Every payment certificate approved before the
upgrade is locked at the figures it was approved at (Figures as Certified), so a
later change to its contract's terms does not move money that was already
billed. Nothing else needs a step of its own.

## History

These modules were first published as separate repositories (`construction_project_management`,
`construction_requests`, `construction_requests_payroll`, `construction_requests_purchase`,
`construction_store`, `construction_attendance`, `construction_payroll`). Those are archived;
this repository carries on with every module's commits.

## License

LGPL-3. See [LICENSE](LICENSE).
