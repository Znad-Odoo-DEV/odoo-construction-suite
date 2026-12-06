# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_attendance_sheet')
class TestLastMonthWithoutPayslip(TransactionCase):
    """The absence on last month's advance days is taken back only where last
    month's payslip says the advance was paid. With no payslip for last month
    nobody knows it was, and nothing is deducted: in November 2026 people were
    charged for October advance days they had never been given."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.employee = cls.env['hr.employee'].create({
            'name': "Last Month Test Worker", 'company_id': cls.company.id,
            'wage': 3100.0})
        cls.sheet = cls.env['construction.attendance.sheet'].create({
            'company_id': cls.company.id,
            'start_date': date(2026, 11, 1), 'last_date': date(2026, 11, 25)})
        cls.deduction = cls.env.ref('construction_payroll.attachment_type_salary_deduction')
        cls.Row = cls.env['construction.attachment']

    def _summary(self, state):
        return self.env['construction.attendance.summary'].create({
            'sheet_id': self.sheet.id,
            'employee_id': self.employee.id,
            'has_advance': True,
            'last_month_advance': state,
            'absence_last_month': 2.0,
            'absence_last_dates': "27/10/2026, 28/10/2026",
            'penalty_last_month': 1.0,
            'penalty_last_detail': "29/10/2026",
        })

    def _deductions(self):
        return self.Row.search([
            ('employee_id', '=', self.employee.id),
            ('month', '=', 'NOV'), ('year', '=', '2026'),
            ('type_id', '=', self.deduction.id),
            ('name', 'like', 'Deduction for last month'),
        ])

    def test_no_payslip_last_month_deducts_nothing(self):
        summary = self._summary('unknown')
        self.sheet._create_period_attachments(summary, 'NOV', 2026, 31)
        self.assertFalse(self._deductions())
        note = self.sheet._build_payslip_note(summary)
        self.assertIn("nothing deducted for last month", note)
        self.assertIn("2.0 absence day(s) - 27/10/2026, 28/10/2026", note)
        self.assertIn("check it by hand", note)
        self.assertNotIn("via attachment", note)

    def test_advance_paid_last_month_is_still_deducted(self):
        summary = self._summary('granted')
        self.sheet._create_period_attachments(summary, 'NOV', 2026, 31)
        row = self._deductions()
        self.assertEqual(len(row), 1)
        # three days (two absences, one holiday penalty) at 3,100 / 31
        self.assertAlmostEqual(row.value, 300.0, places=2)
        self.assertIn("Absence last month (via attachment)",
                      self.sheet._build_payslip_note(summary))

    def test_no_payslip_found_is_what_the_map_says(self):
        """The real entry point: a sheet asks last month's payslips, and an
        employee with none comes back unknown."""
        state = self.env['construction.payslip']._construction_advance_paid_map(
            self.employee, 'OCT', 2026, date(2026, 10, 26))
        self.assertEqual(state.get(self.employee.id, ('unknown', 0))[0], 'unknown')

    def test_staff_line_without_payslip_last_month_deducts_nothing(self):
        staff = self.env['construction.staff.attendance'].create({
            'company_id': self.company.id, 'month': '11', 'year': 2026})
        line = self.env['construction.staff.attendance.line'].create({
            'staff_attendance_id': staff.id,
            'employee_id': self.employee.id,
            'basic_salary': 3100.0,
            'last_month_advance': 'granted',
            'last_month_absence': 2,
        })
        # The attachment a payslip made for the line; it follows the line.
        row = self.Row.create({
            'name': "Deduction for last month - 2 absence day(s)",
            'employee_id': self.employee.id, 'type_id': self.deduction.id,
            'month': 'NOV', 'year': '2026', 'value': 0.0,
            'staff_line_id': line.id,
        })
        line.write({'last_month_absence': 2})
        self.assertAlmostEqual(row.value, 200.0, places=2)
        line.write({'last_month_advance': 'unknown'})
        self.assertEqual(row.value, 0.0)
        self.assertIn("No payslip found for last month", row.name)
