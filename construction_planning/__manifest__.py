# -*- coding: utf-8 -*-
{
    'name': "Construction Planning",
    'summary': "The programme: when the priced work is meant to happen",
    'description': """
Construction Planning
=====================

The programme, cost loaded off the bill of quantities.

* Weights are worked out from the money, not typed.
* Baseline dates are written once; working dates move.
* A summary activity is worth what it holds.
* Predecessor logic that cannot loop; clashes are flagged.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['construction_boq', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'security/construction_planning_security.xml',
        'data/construction_planning_data.xml',
        'views/construction_programme_views.xml',
        'views/construction_programme_activity_views.xml',
        'views/project_project_views.xml',
        'views/construction_planning_menus.xml',
    ],
    'installable': True,
}
