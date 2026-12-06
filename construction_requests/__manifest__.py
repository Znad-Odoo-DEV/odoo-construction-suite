# -*- coding: utf-8 -*-
{
    'name': "Construction Requests",
    'summary': "Employee and site requests: advance, resignation, payment certificate, variation order",
    'description': """
Construction Requests
=====================

Employee and site requests in one model: leave, advance, material, payment
certificates and more.

Each request has a type, the review chain that type asks for (project engineer,
HR, approver), and the numbering that type uses: one sequence per type, or one
sequence per company and project.

Four kinds are raised here: the site payment certificate and the variation
order on a project, the advance and the notice of resigning for a person.
Material, inspection, certificate and leave requests are raised in Odoo
Approvals and Time Off.
""",
    'author': "Znad-Odoo-DEV",
    'website': "https://github.com/Znad-Odoo-DEV/odoo-construction-suite",
    'category': 'Human Resources',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'hr', 'project', 'stock'],
    'data': [
        'security/construction_requests_groups.xml',
        'security/ir.model.access.csv',
        'security/construction_requests_record_rules.xml',
        'data/construction_request_type_data.xml',
        'views/construction_request_views.xml',
        'views/request_approver_views.xml',
        'views/construction_request_type_views.xml',
        'views/construction_request_sequence_views.xml',
        'views/res_users_views.xml',
        'views/construction_requests_menus.xml',
        'report/construction_request_signature.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_requests/static/src/scss/requests.scss',
        ],
    },
    'application': True,
    'installable': True,
}
