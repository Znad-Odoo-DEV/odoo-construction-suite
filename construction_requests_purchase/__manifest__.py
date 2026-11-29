# -*- coding: utf-8 -*-
{
    'name': "Construction Requests / Purchase",
    'summary': "The material request a purchase order, a bill or a payment answers",
    'description': """
Construction Requests / Purchase
================================

Records, on the purchase order and on the accounting documents raised from it,
which approved material request they answered. Also links a purchase agreement
(blanket order) to a project and to a framework subcontract, and a payment
certificate to the agreement it claims against.

auto_install, so it arrives by itself wherever requests, purchase and
accounting are all there.
""",
    'author': "Znad-Odoo-DEV",
    'website': "https://github.com/Znad-Odoo-DEV/construction_requests_purchase",
    'category': 'Purchases',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['construction_requests', 'construction_requests_subcontract', 'purchase', 'purchase_requisition', 'account'],
    'data': [
        'views/purchase_order_views.xml',
        'views/account_move_views.xml',
        'views/construction_request_views.xml',
        'views/purchase_requisition_views.xml',
    ],
    'auto_install': True,
    'installable': True,
}
