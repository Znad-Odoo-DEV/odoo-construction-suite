# -*- coding: utf-8 -*-
{
    'name': "Construction Subcontract Orders",
    'summary': "The call-offs raised against a subcontract, and their LPOs",
    'description': """
Construction Subcontract Orders
===============================

A framework subcontract with orders (call-offs) raised against it. Each order
records which subcontract, which project, one purchase order and where it has
got to (draft, sent for LPO, LPO approved).

The purchase order is built from the subcontract's own items and costed to the
project's analytic account. One purchase order per order, made once.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['construction_subcontract', 'construction_requests_subcontract', 'purchase',
                'construction_project'],
    'data': [
        'security/ir.model.access.csv',
        'security/construction_subcontract_order_security.xml',
        'data/construction_subcontract_order_data.xml',
        'views/construction_subcontract_order_views.xml',
    ],
    'installable': True,
}
