# -*- coding: utf-8 -*-
{
    'name': "Construction Subcontracts",
    'summary': "Subcontractor agreements, their bill of quantities and what is done",
    'description': """
Construction Subcontracts
=========================

The agreement with a subcontractor on a project: what was contracted, at what
rates, how much is retained, how much was advanced, and how much of it has
actually been done.

The contract owns its items and sectors, and the amounts certified are added up
from them rather than typed. A contract is closed once nothing is open on it; a
subcontracts administrator can close it all the same after confirming what is,
and the chatter keeps it.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'project', 'account'],
    'data': [
        'security/construction_subcontract_groups.xml',
        'security/ir.model.access.csv',
        'security/construction_subcontract_security.xml',
        'data/construction_subcontract_sequence.xml',
        'views/construction_subcontract_views.xml',
        'views/construction_subcontract_sector_views.xml',
        'views/construction_subcontract_close_views.xml',
        'views/construction_subcontract_menus.xml',
    ],
    'application': True,
    'installable': True,
}
