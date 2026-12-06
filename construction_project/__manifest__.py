# -*- coding: utf-8 -*-
{
    'name': "Construction Projects",
    'summary': "Construction projects: their zones, their trades, what they are",
    'description': """
Construction Projects
=====================

The base of the construction suite: what a construction project is, the parts
of it work happens in, and the trades that work is classified by.

* Projects: Odoo's project.project, extended with a job number, the employer,
  contract value, dates and built-up area.
* Zones: where the work is - a building, a block, a floor, a villa. They nest.
* Work types: what the work is - disciplines and the trades under them. They
  nest too. Progress is measured as a quantity of one work type in one zone.
* Close-out: practical completion, handover, the defects liability period and
  the final account, with a status read off those dates, To-Dos for the two
  halves of the retention, and Close refused while measurements or
  subcontracts are still open.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'project', 'uom'],
    'data': [
        'security/construction_project_groups.xml',
        'security/ir.model.access.csv',
        'security/construction_project_security.xml',
        'data/construction_work_type_data.xml',
        'views/construction_project_zone_views.xml',
        'views/construction_work_type_views.xml',
        'views/project_project_views.xml',
        'views/construction_project_close_wizard_views.xml',
        'views/construction_project_menus.xml',
    ],
    'application': True,
    'installable': True,
}
