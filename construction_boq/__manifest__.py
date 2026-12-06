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
  A revision copies every item, so a module that keeps records against the
  items (measurements) can refuse it.
* Variations: a Variation Order is approved as a request of its own type and
  its items are priced on the approved bill itself, in a Variations bill, each
  naming the order it comes from.
* Materials: each item lists the materials it consumes, and material norms
  give the materials and man-hours one unit of a kind of work needs, by a rate
  with waste or by a formula.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['construction_project', 'construction_requests', 'mail', 'uom', 'product', 'stock',
                'purchase'],
    'data': [
        'security/ir.model.access.csv',
        'security/construction_boq_security.xml',
        'data/construction_boq_data.xml',
        'views/construction_boq_material_norm_views.xml',
        'views/construction_boq_views.xml',
        'views/construction_boq_section_views.xml',
        'views/construction_boq_line_views.xml',
        'views/construction_boq_package_views.xml',
        'views/project_project_views.xml',
        'views/construction_boq_menus.xml',
    ],
    'installable': True,
}
