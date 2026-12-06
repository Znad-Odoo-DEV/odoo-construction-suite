# -*- coding: utf-8 -*-
{
    'name': "Construction Progress",
    'summary': "What was built, measured against what was priced and programmed",
    'description': """
Construction Progress
=====================

A quantity, measured against a priced item, in a named zone, between two dates.

* Nobody types a percentage: it is the quantity over what the bill allows.
* What was measured before is computed, never stored.
* Over-measurement is checked on each zone and on the item as a whole, shown
  item by item, and only the project manager can submit such a sheet. An
  approved sheet is locked and approval goes in date order.
* Earned value and schedule variance flow up to activities, programmes and
  projects, with an S-curve of planned against earned on the project.
* The measured rate is the rate claimed: a line keeps its item's rate once the
  sheet is submitted.
* Client invoicing: an approved measurement raises its draft interim payment
  invoice, less the retention and the advance recovery; the contract advance
  and the retention releases are invoiced from the project, which shows what
  is left of each.
* The Interim Payment Certificate prints from a submitted or approved
  measurement on the company's letterhead, in English or Arabic.
* Month-end revenue accrual (IFRS 15): work done against work billed, per job,
  as a draft entry and its reversal.
* The opening measurement: a job billed outside Odoo before its client
  invoicing started here begins with one Opening Measurement, the quantities
  done up to a cut-off date and the work billed outside Odoo up to that date.
  It counts as earned and previous work but is never invoiced, and the
  month-end accrual counts its amount as billed.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['construction_planning', 'account', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'security/construction_progress_security.xml',
        'data/construction_progress_data.xml',
        'views/construction_progress_period_views.xml',
        'views/construction_progress_line_views.xml',
        'views/construction_progress_curve_views.xml',
        'views/construction_programme_views.xml',
        'views/project_project_views.xml',
        'views/construction_progress_invoice_views.xml',
        'wizard/construction_retention_release_views.xml',
        'wizard/construction_revenue_accrual_views.xml',
        'report/construction_ipc_report.xml',
        'views/construction_progress_menus.xml',
    ],
    'installable': True,
}
