# -*- coding: utf-8 -*-
{
    'name': "Construction Store",
    'summary': "The site stores, and what they issue charged to the bill of quantities",
    'description': """
Construction Store
==================

A site store is a location, an item is a product, and what is on the shelf is
a quant. What Odoo does not have is the one thing a construction site cares
about - which project a store belongs to - so that is what this adds: a
project and a storekeeper on the location, and a project on the transfer.

* Material charged to the bill: each consumption line names the BOQ item it
  was used for, and must once the project's bill of quantities is approved; a
  return keeps the item of the issue it returns. A purchase order line can
  name a BOQ item too, and the receipt and the vendor bill carry it.
* The site engineer's approval: a consumption of a material of the approved
  bill waits for a Site / Planning Engineer before it leaves the store, with a
  silent To-Do for the project manager; changing an approved line asks again.
* Periodic materials: while a product is valued periodically, a project's
  cost is what its vendor bills charged to it, and a transfer between the
  stores of two projects moves the cost in analytic only.
* BOQ Cost Control: one row per BOQ item with its estimated cost, the
  materials issued to it, the direct purchases billed to it, the subcontract
  work certified against it, the total, what is left and the share used.
* Dashboard: Progress and Planning opens on the projects' key figures - BOQ
  value, budgeted and actual cost, materials, subcontract work and retention,
  consumptions waiting for an engineer, charts, items over budget, the
  subcontracts with what each committed, certified, billed and paid, and
  alerts. With approved measurements it adds earned value, CPI, SPI, EAC and
  an S-curve; labour is what the project's timesheets cost (hours at the
  employee's hourly cost, overtime at its factor), the same figure on every
  card and chart. In English and Arabic, light and dark, and on a phone.
* Weekly project update: every week the manager of each running construction
  project gets a To-Do to write the project's update (Odoo's own Project
  Update), none while the last one is still open.
""",
    'author': "Znad-Odoo-DEV",
    'website': "https://github.com/Znad-Odoo-DEV/odoo-construction-suite",
    'category': 'Inventory',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': [
        'stock', 'project', 'hr', 'construction_boq', 'stock_account', 'purchase_stock',
        'project_stock_account', 'project_purchase',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/construction_store_security.xml',
        'security/construction_store_site_access.xml',
        'security/construction_store_engineer_access.xml',
        'views/stock_location_views.xml',
        'views/stock_picking_views.xml',
        'views/stock_move_views.xml',
        'views/purchase_order_views.xml',
        'views/account_move_views.xml',
        'report/construction_boq_cost_report_views.xml',
        'views/construction_boq_views.xml',
        'views/res_users_views.xml',
        'views/hr_employee_views.xml',
        'views/construction_project_dashboard_views.xml',
        'views/project_update_templates.xml',
        'data/construction_store_data.xml',
        'data/ir_cron_data.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_store/static/src/dashboard/**/*',
        ],
        'web.assets_unit_tests': [
            'construction_store/static/tests/**/*.test.js',
        ],
    },
    'installable': True,
}
