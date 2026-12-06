# -*- coding: utf-8 -*-
{
    'name': "Construction Requests / Purchase",
    'summary': "The subcontract's purchase order and the bill of a payment certificate",
    'description': """
Construction Requests / Purchase
================================

Purchase orders and payments keep the sector and the kind of material they are
for. Also links a purchase agreement (blanket order) to a project and to a
framework subcontract, and a payment certificate to the agreement it claims
against.

auto_install, so it arrives by itself wherever requests, purchase and
accounting are all there.

A subcontract's purchase order
------------------------------
A contract raises one purchase order, its commitment: one line per item at
the item's rate, on the project's analytic accounts, with the contract's VAT.
Items are ordered as their own service when they have one billed on received
quantities, otherwise as the "Subcontract Work" service. The order is for the
site store of the contract's project (its Receipts as Deliver To) when the
project has one in the contract's company, else the company's default; its
lines are services, so nothing is received through it. The contract also
names the subcontractor's retention and advance accounts, which its bills
need.

The bill of a payment certificate
---------------------------------
An approved certificate makes its own draft vendor bill: the work it
certifies is received on the contract's purchase order and billed from it, on
the items' expense accounts and the project; the retention held, the advance
recovered, any penalty and the materials issued to the subcontractor come off
as credit lines on the subcontractor's retention and advance accounts and the
company's penalty and materials accounts, with the
VAT on the whole. A certificate drawing the advance is billed as one debit on
the advance account, and retention released as a debit on the retention
account. The bill is checked against the certificate's sub total
and net payable before it is handed over.
""",
    'author': "Znad-Odoo-DEV",
    'website': "https://github.com/Znad-Odoo-DEV/odoo-construction-suite",
    'category': 'Purchases',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['construction_requests', 'construction_requests_subcontract', 'purchase',
                'purchase_requisition', 'project_purchase', 'account'],
    'data': [
        'security/ir.model.access.csv',
        'data/product_data.xml',
        'views/purchase_order_views.xml',
        'views/account_move_views.xml',
        'views/construction_request_views.xml',
        'views/construction_request_cancel_wizard_views.xml',
        'views/purchase_requisition_views.xml',
        'views/construction_subcontract_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'auto_install': True,
    'installable': True,
}
