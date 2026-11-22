# -*- coding: utf-8 -*-
{
    'name': "Construction Requests / Subcontracts",
    'summary': "Site payment certificates: what a subcontractor claims, against what",
    'description': """
Construction Requests / Subcontracts
====================================

A site payment certificate is a request of type SPC, and what it claims is
quantities against the sectors of a subcontract. It adds certificate lines and
sector claims to a request, and answers how much of each sector has actually
been certified.

auto_install, so it appears by itself when both sides are there.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/construction_project_management',
    'category': 'Services/Project',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['construction_requests', 'construction_subcontract'],
    'data': [
        'security/ir.model.access.csv',
        'views/construction_request_views.xml',
        'report/construction_request_certificate_report.xml',
    ],
    'auto_install': True,
    'installable': True,
}
