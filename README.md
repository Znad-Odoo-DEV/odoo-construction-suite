# Construction Project Management for Odoo 19

A suite of Odoo 19 modules for a construction contractor. It takes a job from
the priced bill of quantities, through the programme and the measured progress
on site, to the subcontracts let against it and the payment certificates
claimed under them. A quantity is entered once and every total, percentage and
earned-value figure is computed from it, so nothing is typed twice.

Compatible with Odoo 19 Community and Enterprise. License: LGPL-3.

## Modules

| Module | What it does | Depends on |
|---|---|---|
| `construction_project` | Construction fields on projects, nested zones and work types | `base`, `mail`, `project`, `uom` |
| `construction_boq` | Priced bill of quantities: sections, items, packages, quantity by zone, revisions | `construction_project`, `mail`, `uom`, `product` |
| `construction_planning` | Cost-loaded programme with baseline dates and activity logic | `construction_boq`, `mail` |
| `construction_progress` | Measurement sheets, earned value and schedule variance | `construction_planning`, `mail` |
| `construction_subcontract` | Subcontract agreements, items and sectors, retention and advance | `base`, `mail`, `project`, `account` |
| `construction_subcontract_boq` | Links subcontract items to bill items to compare sold and bought rates (auto-install) | `construction_subcontract`, `construction_boq` |
| `construction_subcontract_order` | Call-off orders against a subcontract and their purchase orders | `construction_subcontract`, `construction_requests_subcontract`, `purchase`, `construction_project` |
| `construction_requests_subcontract` | Site payment certificates on requests (auto-install) | `construction_requests`, `construction_subcontract` |
| `construction_progress_planning` | The application: one menu tying all of the above together | all modules above except the two auto-install bridges |

`construction_requests` is a separate repository and must be on the addons path.

## Install order

1. `construction_requests` (separate repo)
2. `construction_project`
3. `construction_boq`, `construction_planning`, `construction_progress`
4. `construction_subcontract`, `construction_subcontract_boq`, `construction_requests_subcontract`, `construction_subcontract_order`
5. `construction_progress_planning`

Installing `construction_progress_planning` pulls in the chain automatically.

## License

LGPL-3
