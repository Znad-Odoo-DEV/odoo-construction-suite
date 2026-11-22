# -*- coding: utf-8 -*-
{
    'name': "Construction Progress and Planning",
    'summary': "Construction projects, priced, programmed, measured and let",
    'description': """
Construction Progress and Planning
==================================

The application. Install this one and the modules under it come with it, into a
single menu, in the order a construction office works:

* Projects - what is being built, and the zones the work happens in
* Bill of Quantities - what it was priced at, item by item, by zone
* Planning - when it is meant to happen, cost loaded off the bill
* Progress - what has been built, and therefore what has been earned
* Subcontracts - what it is being bought for, beside what it was sold for

A zone holds a share of a bill item, a package is a set of bill items, an
activity delivers a package and a measurement claims quantities of bill items,
so no figure is typed twice.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/construction_project_management',
    'category': 'Services/Project',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': [
        'construction_project',
        'construction_boq',
        'construction_planning',
        'construction_progress',
        'construction_subcontract',
        'construction_subcontract_boq',
        'construction_subcontract_order',
    ],
    'data': [
        'security/construction_progress_planning_groups.xml',
        'views/construction_progress_planning_menus.xml',
    ],
    'application': True,
    'installable': True,
}
