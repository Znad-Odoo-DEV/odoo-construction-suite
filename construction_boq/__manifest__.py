# -*- coding: utf-8 -*-
{
    'name': "Construction Bill of Quantities",
    'summary': "What the job was priced at, item by item, revision by revision",
    'description': """
Construction Bill of Quantities
===============================

The priced bill, and everything that is worked out from it.

* One model for every trade: the trade is a column, the totals are sums.
* Two rates: what the item is sold at and what it is budgeted to cost.
* Quantity by zone: how much of an item sits in which zone.
* Packages: the items that get let, planned and claimed as one thing.
* Revisions: one approved bill per project; approving one supersedes the last.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/construction_project_management',
    'category': 'Services/Project',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['construction_project', 'mail', 'uom', 'product'],
    'data': [
        'security/ir.model.access.csv',
        'data/construction_boq_data.xml',
        'views/construction_boq_views.xml',
        'views/construction_boq_section_views.xml',
        'views/construction_boq_line_views.xml',
        'views/construction_boq_package_views.xml',
        'views/project_project_views.xml',
        'views/construction_boq_menus.xml',
    ],
    'installable': True,
}
