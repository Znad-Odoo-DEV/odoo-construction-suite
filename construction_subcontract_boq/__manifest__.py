# -*- coding: utf-8 -*-
{
    'name': "Construction Subcontracts and the Bill",
    'summary': "What an item was sold for, beside what it is being bought for",
    'description': """
Construction Subcontracts and the Bill
======================================

For each subcontract item: what it was sold at, what it is being bought at, and
therefore whether letting this package at this rate makes money.

A subcontract item may name the bill item it buys, and a subcontract may name
the work package it covers. Both links are optional: attendance, temporary
works and provisional sums have no bill item behind them. The bill rate is
deliberately not copied onto a new subcontract item.

Installs itself as soon as both sides are there.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['construction_subcontract', 'construction_boq'],
    'data': [
        'views/construction_subcontract_views.xml',
        'views/construction_subcontract_boq_menus.xml',
    ],
    'auto_install': True,
    'installable': True,
}
