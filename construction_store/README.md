# Construction Store

Odoo 19 module that ties a site store to a project, on top of the native inventory,
and charges what the site consumes to the bill of quantities.

## Features

- A project and a storekeeper on the stock location, and a project on the transfer
  (the site it was consumed on, or the store it was received into).
- Site storekeepers see and move the stock of their own site stores only, can send to
  another store, and tools handed to an employee are kept in a custody location.
- Each consumption line names the BOQ item it was used for, and must once the
  project's bill of quantities is approved. Purchase order lines can name a BOQ item
  too, and the receipt and the vendor bill carry it.
- A consumption of a material of the approved bill waits for a Site / Planning
  Engineer's approval, with a silent To-Do for the project manager.
- While a product is valued periodically, a project's cost is what its vendor bills
  charged to it, and a transfer between two projects' stores moves the cost in
  analytic only.
- BOQ Cost Control report: estimated cost, materials issued, direct purchases,
  subcontract work certified, total, left and share used, per BOQ item.
- Progress and Planning dashboard: BOQ value, budget and actual cost, earned value
  (CPI, SPI, EAC; the cost index waits until enough of the bill has budget rates),
  S-curve, labour from what the project's timesheets cost, the project's
  subcontracts with what each committed, certified, billed and paid, items over
  budget and alerts. English and Arabic, light and dark mode.
- Weekly project update: a new Project Update of a construction project opens with
  the dashboard figures, and a weekly scheduled action gives the manager of each
  running job a To-Do to write it.

## Dependencies

- `construction_boq` (in this repository)
- Odoo 19: `stock`, `stock_account`, `purchase_stock`, `project`, `project_stock_account`,
  `project_purchase`, `hr`.

## Installation

1. Put this repository on your Odoo 19 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Store**.

## License

LGPL-3
