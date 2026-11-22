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
* Over-measurement is shown and must be reviewed before a sheet is submitted.
* Earned value and schedule variance flow up to activities, programmes and
  projects.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/construction_project_management',
    'category': 'Services/Project',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['construction_planning', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'data/construction_progress_data.xml',
        'views/construction_progress_period_views.xml',
        'views/construction_progress_line_views.xml',
        'views/construction_programme_views.xml',
        'views/project_project_views.xml',
        'views/construction_progress_menus.xml',
    ],
    'installable': True,
}
