# -*- coding: utf-8 -*-
{
    'name': "Construction Requests / Payroll",
    'summary': "What an approved leave, advance or resignation request produces",
    'description': """
Construction Requests / Payroll
===============================

The bridge between the two. Installed on its own the requests module knows
nothing about payroll and the payroll module knows nothing about requests,
which is how both of them stay small enough to read. This module knows both.

It adds to a request the fields that only a leave, an advance or a resignation
has - dates of leave, a ticket, a reason for resigning - and it says what
approving one produces:

* an annual or emergency leave request makes the leave allowance and the ticket
* an advance request makes the advance, with the installments already scheduled;
  it is submitted with the request form its employee signed, printed from it.
  One paid back separately is deducted from no salary
* a notice of resigning opens the final settlement

auto_install, so it appears by itself when both sides are there and nobody has
to know it exists.
""",
    'author': "Znad-Odoo-DEV",
    'website': "https://github.com/Znad-Odoo-DEV/odoo-construction-suite",
    'category': 'Human Resources',
    'version': '19.0.1.1.0',
    'license': 'LGPL-3',
    'depends': ['construction_requests', 'construction_payroll'],
    'data': [
        'security/ir.model.access.csv',
        'data/leave_approval_mail_templates.xml',
        'data/advance_approval_mail_template.xml',
        'report/construction_request_payroll_reports.xml',
        'report/advance_request_form_report.xml',
        'views/construction_request_views.xml',
        'views/advance_request_form_views.xml',
    ],
    'auto_install': True,
    'installable': True,
}
