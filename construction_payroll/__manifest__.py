# -*- coding: utf-8 -*-
{
    'name': 'Construction Payroll',
    'version': '20.0.1.4.0',
    'summary': 'Attendance-driven payroll for construction labour and staff: '
               'payslips, overtime, project cost split, salary batches and '
               'employee expenses',
    'description': """
Construction Payroll
====================
Attendance-driven payroll for construction companies, built on Odoo
Enterprise Payroll and the UAE payroll localisation.

* Company payroll configuration (code, abbreviation, period start day, weekly
  off day, overtime premiums, salary journal)
* Employee classification by Odoo's own Employee Type (Odoo's Employee and
  Business Leader types = office staff, the Worker type added here and every other type = labour),
  overtime terms and an analytic account per employee
* Monthly attendance sheets for labour (from hr.attendance and hr.leave) and
  for office staff, with advance-day review
* Payslips with daily lines, overtime and a per-project cost split
* Salary batches with a journal entry carrying the employee analytics
* Advances, fines, leave and ticket expenses, on-hold amounts, end of service
* Salary attachment types; public holidays read from Odoo's own Public
  Holidays (Time Off)
* Payroll dashboard, security groups and multi-company record rules
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Human Resources/Payroll',
    'license': 'LGPL-3',
    # hr_payroll defines registration_number on hr.employee and
    # l10n_ae_hr_payroll the four allowance columns on hr.version; both are
    # read by related fields here, which the ORM resolves at load, so both
    # must be loaded first. ``project`` and ``account`` are needed because
    # fields point at project.project, account.move, account.journal and
    # account.account, which cannot be resolved from an optional module.
    # The employee's Hourly Cost is in ``hr`` itself on Odoo 20.
    'depends': ['base', 'mail', 'hr', 'hr_payroll', 'l10n_ae_hr_payroll', 'project', 'account'],
    'data': [
        'security/construction_payroll_groups.xml',
        'security/ir.access.csv',
        'data/hr_employee_type_data.xml',
        # Before the attachment types: each of those points at an expense
        # type by xmlid, and a ref cannot resolve forwards.
        'data/construction_expense_type_data.xml',
        'data/construction_attachment_type_data.xml',
        'data/construction_sequence_data.xml',
        'views/res_company_views.xml',
        'views/hr_employee_views.xml',
        'views/construction_expense_type_views.xml',
        'views/construction_attachment_type_views.xml',
        'views/construction_attendance_sheet_views.xml',
        'views/construction_staff_attendance_views.xml',
        'views/construction_attachment_views.xml',
        'wizard/construction_payslip_generate_wizard_views.xml',
        'wizard/construction_payslip_print_wizard_views.xml',
        'views/construction_payslip_views.xml',
        'wizard/construction_payslip_advance_wizard_views.xml',
        'views/construction_salary_batch_views.xml',
        'views/construction_expenses_views.xml',
        'views/construction_dashboard_views.xml',
        'report/construction_payslip_report.xml',
        'report/construction_salary_batch_report.xml',
        'views/construction_payroll_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_payroll/static/src/scss/dashboard.scss',
            'construction_payroll/static/src/js/dashboard.js',
            'construction_payroll/static/src/xml/dashboard.xml',
        ],
        'web.assets_web_dark': [
            'construction_payroll/static/src/scss/dashboard.dark.scss',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'application': True,
    'installable': True,
}
