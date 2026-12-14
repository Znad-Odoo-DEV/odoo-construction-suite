{
    'name': 'Construction Attendance',
    'version': '19.0.1.3.0',
    'category': 'Human Resources/Attendances',
    'summary': 'Sync biometric punches and manage daily attendance, overtime and reporting',
    'description': """
Construction Attendance
=======================
Fetches punches from BioCloud biometric devices, computes worked hours and
overtime per employee and day, and mirrors the results into hr.attendance.
Includes a machine-to-project configuration, API settings, project timesheet
generation, a leave approval email workflow and an attendance analysis
(pivot/graph) reporting section. Machines can also send their punches straight
to Odoo (ZKTeco ADMS); silent machines and failing syncs are reported, night
shifts, several sites a day and mobile check-in with a site zone are handled.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'license': 'LGPL-3',
    'application': True,
    'installable': True,
    # hr_timesheet and project: the punches are carried into timesheet hours
    # per project (models/construction_attendance_timesheet.py).
    # hr_holidays is a hard dependency: hr_leave.py inherits hr.leave, and a
    # model cannot be inherited when it may not be in the registry.
    # construction_payroll provides the employee fields and helpers used here.
    'depends': ['base', 'mail', 'hr_attendance', 'hr_holidays',
                'hr_timesheet', 'project', 'construction_payroll'],
    'data': [
        # Security (groups & record rules before the access CSV that references them)
        'security/construction_attendance_security.xml',
        'security/ir.model.access.csv',
        # Data
        'data/config_parameters.xml',
        'data/construction_attendance_cron.xml',
        'data/construction_timesheet_cron.xml',
        'data/transfer_to_hr_attendance.xml',
        # The email a first approval of a leave sends to the office. Before
        # the view that offers it on the leave type.
        'data/leave_approval_mail_templates.xml',
        # Views & actions (must load before the menus that reference them)
        'views/construction_attendance_machine_views.xml',
        'views/construction_attendance_punch_views.xml',
        'views/construction_attendance_line_views.xml',
        'views/construction_attendance_line_site_views.xml',
        'views/project_project_views.xml',
        'views/resource_calendar_views.xml',
        'views/res_config_settings_views.xml',
        'views/construction_attendance_views.xml',
        'views/construction_attendance_dashboard_views.xml',
        'views/hr_leave_type_views.xml',
        'views/hr_leave_views.xml',
        'wizard/construction_leave_approval_email_views.xml',
        # Menus (last)
        'views/construction_attendance_menu.xml',
        # After the menus: its menu sits under the configuration menu.
        'views/construction_attendance_device_command_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_attendance/static/src/scss/dashboard.scss',
            'construction_attendance/static/src/js/dashboard.js',
            'construction_attendance/static/src/js/attendance_menu.js',
            'construction_attendance/static/src/xml/dashboard.xml',
        ],
        'web.assets_web_dark': [
            'construction_attendance/static/src/scss/dashboard.dark.scss',
        ],
    },
    'post_init_hook': 'post_init_hook',
}
