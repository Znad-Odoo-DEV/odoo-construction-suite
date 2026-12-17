# Construction ERP for Odoo 20

Odoo 20 modules for a construction contractor, in one repository. They take a job
from the priced bill of quantities, through the programme and the measured progress
on site, to the subcontracts let against it and the payment certificates claimed
under them, and they cover the site requests, the site stores, attendance and payroll
around it. A quantity is entered once and every total, percentage and earned-value
figure is computed from it, so nothing is typed twice.

- **Odoo 20**, branch `20.0`. 15 modules. The Odoo 19 version is on branch `19.0`.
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
| `construction_progress` | Measurement sheets, earned value and schedule variance, client interim invoices, advance and retention, the printed Interim Payment Certificate, the opening measurement of a job billed before Odoo and the month-end revenue accrual | `construction_planning`, `mail`, `account` |
| `construction_subcontract` | Subcontract agreements, items and sectors, retention and advance, rate-only contracts with an agreed ceiling, closing a contract | `base`, `mail`, `project`, `account` |
| `construction_subcontract_boq` | Links subcontract items to bill items to compare sold and bought rates; a contract bought above the bill is approved by the project manager (auto-install) | `construction_subcontract`, `construction_boq` |
| `construction_subcontract_order` | Call-off orders against a subcontract and their purchase orders | `construction_subcontract`, `construction_requests_subcontract`, `purchase`, `construction_project` |
| `construction_progress_planning` | The application: one menu tying all of the above together | the modules above |

### Requests

| Module | What it does | Depends on |
|---|---|---|
| `construction_requests` | Site and employee requests: site payment certificates, variation orders, advances and notices of resigning, with approvals and printable forms | `base`, `mail`, `hr`, `project`, `stock` |
| `construction_requests_subcontract` | Site payment certificates: what a subcontractor claims, against what, with billed %, retention release, advance cap, materials issued, figures locked once approved and an A4 landscape print (auto-install) | `construction_requests`, `construction_subcontract`, `stock_account` |
| `construction_requests_purchase` | The purchase order of a subcontract, the vendor bill of each certificate, what a contract committed, certified, billed and paid, and cancelling an approved certificate (auto-install) | `construction_requests`, `construction_requests_subcontract`, `purchase`, `purchase_requisition`, `project_purchase`, `account` |
| `construction_requests_payroll` | What an approved advance or resignation request creates in payroll (auto-install) | `construction_requests`, `construction_payroll` |

### Site stores

| Module | What it does | Depends on |
|---|---|---|
| `construction_store` | The site stores of each project, consumption charged to BOQ items with the site engineer's approval, BOQ cost control, the Progress and Planning dashboard and the weekly project update | `construction_boq`, `stock`, `stock_account`, `purchase_stock`, `project`, `project_stock_account`, `project_purchase`, `hr` |

### Attendance and payroll (Enterprise)

| Module | What it does | Depends on |
|---|---|---|
| `construction_payroll` | Attendance-driven payroll for labour and staff, classified by Odoo's Employee Type and reading Odoo's Public Holidays: payslips, overtime, salary batches, end of service and a dashboard | `hr`, `hr_payroll`, `l10n_ae_hr_payroll`, `project`, `account` |
| `construction_attendance` | Biometric punch sync (BioCloud, or machines sending to Odoo over ZKTeco ADMS), daily worked hours and overtime, late and early minutes, night shifts, several sites a day, mobile check-in with a site zone, machine alerts, device-to-project mapping, project timesheets priced at the salary of their period, and a dashboard | `hr_attendance`, `hr_holidays`, `hr_timesheet`, `project`, `construction_payroll` |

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
git clone -b 20.0 https://github.com/Znad-Odoo-DEV/odoo-construction-suite.git
```

Add the cloned folder to your `addons_path`, update the apps list, then install what
you need:

1. `construction_progress_planning`: the project application; it pulls in its chain.
2. `construction_requests`: its bridges install by themselves once the other side is there.
3. `construction_store`: it needs the bill of quantities.
4. `construction_payroll`, then `construction_attendance` (Enterprise).

Each module's own README covers its settings and groups.

## Odoo 20

The `20.0` branch is the `19.0` modules ported to Odoo 20: access rights as
`ir.access` (Odoo 20 merges model access and record rules), the typed
`ir.config_parameter` getters, `formatted_read_group`, OWL 3 templates, Material
Symbols icons, and the renamed fields of stock, purchase, units of measure and
time off.

- **Tested on Odoo 20 Community:** the twelve modules that need no Enterprise
  app install and their tests pass: `construction_project`, `construction_boq`,
  `construction_planning`, `construction_progress`, `construction_progress_planning`,
  `construction_subcontract`, `construction_subcontract_boq`,
  `construction_subcontract_order`, `construction_requests`,
  `construction_requests_subcontract`, `construction_requests_purchase` and
  `construction_store`.
- **Need Odoo 20 Enterprise, not tested here:** `construction_payroll`,
  `construction_attendance` and `construction_requests_payroll`. One part of
  them needs a redesign on Odoo 20 before they are used there: the overtime
  (Odoo 20 computes it with `hr.time.rule`). The salary of office staff is
  hidden from the HR Admin group in reads, forms and exports, not in the
  chatter: Odoo 20 writes a tracked change into the text of its message.
- **Employee Type on Odoo 20:** Odoo 20 keeps the Employee Type as a record
  (`hr.employee.type`) and has no Worker type, so `construction_payroll` adds
  one. Odoo's own *Employee* and *Business Leader* types are office, engineer
  and management staff (staff sheet, no overtime); the *Worker* type, every other type and no type at all are labour.
  A new hire gets the Worker type. Only HR managers may read the type on
  Odoo 20, so the payroll rules, sheets and dashboard and the attendance line
  read it as the system: payroll officers and time keepers are not refused.
- **From an Odoo 19 database:** bring these modules to the latest `19.0` first,
  so the data steps of 19.0.1.2.0 below have run, then upgrade the database to
  Odoo 20.

## Upgrading attendance and payroll to 20.0.1.4.0

Update both modules together. Office staff are the employees with Odoo's
Employee or Business Leader type; the Worker type this module adds, every
other type and no type are labour. For a database coming from Odoo 19, the
office staff of Odoo 19 stay office staff: a contract version that was
Employee there and has neither of the two office types now gets Odoo's
Employee type. A version that was Worker and has no type yet gets the Worker
type; any other type is kept. The log counts both. The attendance line's
Employee Type is set again from the employee's type and has two values, Office Staff and Labour: a saved filter
of your own on another value has to be changed. Nothing is posted in the
chatter, and the late and early minutes of past days are not recomputed.

## Upgrading attendance and payroll to 20.0.1.3.0

Update both modules together. The attendance line's Staff and Head office staff
fields, the employee's Office Staff field and its basic Hourly Rate are removed:
the line carries the employee's Employee Type instead (filled by the update),
the rules and sheets read Employee Type, and the project hour is Odoo's own
Hourly Cost. A saved filter, a custom view or an automation of your own that
names one of the removed fields has to be changed to Employee Type. The HR Admin
group now sees the attendance lines of the companies selected in the company
switcher, and today's check-ins are mirrored into Odoo Attendances every hour.
On Odoo 19 the same update is attendance 19.0.1.4.0 and payroll 19.0.1.3.0.

## Upgrading to 19.0.1.2.0

Update the modules as usual. What changes for data already in the database:

- **Requests**: material, inspection, certificate and leave requests are no
  longer part of `construction_requests` (raise them in Odoo Approvals and Time
  Off), and the four submittal and clearance kinds are gone. The update
  archives those request kinds, so no new request of them is raised; the
  requests already made stay. The material lines, the material requisition
  print, the leave fields and the material request link on purchase orders,
  bills and payments are removed.
- **Margin %** on bills of quantities, their items, subcontracts and their
  items is a ratio now (it showed 100 times too big); the update recomputes the
  stored values, and the bill totals that still held items of a pending or
  rejected Variation Order.
- **Payroll**: the Workforce field gives way to Odoo's Employee Type (office
  staff become Employee, labour and project staff Worker) and the module's
  public holidays to Odoo's Public Holidays; the update carries both over. The
  salary batch entry charges the employee's analytic account and no project:
  a project's labour is what its timesheets cost.
  `construction.salary.batch.construction_strip_project_analytic(date_from,
  date_to)` takes the projects off older entries (an administrator, from a
  shell; a dry run unless `dry_run=False`).
- **Attendance**: timesheet lines carry their cost.
  `account.analytic.line.construction_reprice_punched_hours(date_from, date_to)`
  prices the lines written before (same rules).
- **Projects**: the retention reminders (on handover and at the end of the
  defects liability period) are no longer raised by the module; the daily
  scheduled action is removed by the update. The two "reminder given" ticks
  stay on the project for automation rules that take this over.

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
