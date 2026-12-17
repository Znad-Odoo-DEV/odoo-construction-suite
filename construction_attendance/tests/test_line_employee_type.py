# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import TransactionCase, new_test_user, tagged

# A day of 2037: a database with real data has its own sheets on the days of 2026,
# and a date has one sheet only.
DAY = date(2037, 10, 12)


@tagged('post_install', '-at_install', 'construction_attendance_employee_type')
class TestLineEmployeeType(TransactionCase):
    """The attendance line reads Odoo's Employee Type of its employee. It
    replaced the Staff and Head office staff fields: Odoo's Employee type =
    office staff, hidden from the time keepers; the Worker type, every other
    type and no type at all are labour."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.office_type = cls.env.ref('hr.contract_type_employee')
        cls.worker_type = cls.env.ref('construction_payroll.employee_type_worker')
        cls.office = cls.env['hr.employee'].create({
            'name': "ET Office Engineer", 'barcode': 'ETL370001',
            'employee_type_id': cls.office_type.id, 'company_id': company.id})
        cls.worker = cls.env['hr.employee'].create({
            'name': "ET Site Worker", 'barcode': 'ETL370002',
            'employee_type_id': cls.worker_type.id, 'company_id': company.id})
        cls.day = cls.env['construction.attendance'].create({
            'name': "ET day", 'date': DAY, 'type': 'Regular Day',
            'line_ids': [
                (0, 0, {'employee_id': cls.office.id, 'attendance_id': cls.office.barcode}),
                (0, 0, {'employee_id': cls.worker.id, 'attendance_id': cls.worker.barcode}),
                (0, 0, {'attendance_id': 'ETL379999'}),
            ],
        })
        lines = cls.day.line_ids
        cls.office_line = lines.filtered(lambda l: l.employee_id == cls.office)
        cls.worker_line = lines.filtered(lambda l: l.employee_id == cls.worker)
        cls.orphan_line = lines - cls.office_line - cls.worker_line
        cls.time_keeper = new_test_user(
            cls.env, 'et_line_keeper',
            'base.group_user,construction_attendance.group_construction_time_keeper',
            company_id=company.id, company_ids=[(6, 0, company.ids)])
        cls.env.flush_all()

    def test_old_copies_are_gone(self):
        fields_ = self.env['construction.attendance.line']._fields
        self.assertNotIn('staff', fields_)
        self.assertNotIn('head_office_staff', fields_)
        self.assertIn('employee_type', fields_)
        self.assertFalse(fields_['employee_type'].groups,
                         "time keepers read and filter on it")
        self.assertEqual(
            [value for value, _label in fields_['employee_type'].selection],
            ['employee', 'worker'], "office or labour, not which of Odoo's types")

    def test_line_follows_the_employee_type(self):
        self.assertEqual(self.office_line.employee_type, 'employee')
        self.assertEqual(self.worker_line.employee_type, 'worker')
        self.assertFalse(self.orphan_line.employee_type)
        self.assertEqual(self.day.head_office_count, 1)

        self.worker.employee_type_id = self.office_type
        self.assertEqual(self.worker_line.employee_type, 'employee')
        self.assertEqual(self.day.head_office_count, 2)
        # Any other of Odoo's types, or none, is labour.
        self.worker.employee_type_id = self.env.ref('hr.contract_type_intern')
        self.assertEqual(self.worker_line.employee_type, 'worker')
        self.assertEqual(self.day.head_office_count, 1)
        self.worker.employee_type_id = self.office_type
        self.assertEqual(self.worker_line.employee_type, 'employee')
        self.worker.employee_type_id = False
        self.assertEqual(self.worker_line.employee_type, 'worker')
        self.assertEqual(self.day.head_office_count, 1)

    def test_time_keeper_sees_labour_not_office_staff(self):
        """A time keeper has no HR rights: the rule and the filter run on the
        line's own field, so nothing is refused; office staff are hidden. A
        line with no employee has no company, so the company part of the rule
        hides it, as it always did."""
        self.assertFalse(self.time_keeper.has_group('hr.group_hr_user'))
        self.assertFalse(self.orphan_line.company_id)
        Line = self.env['construction.attendance.line'].with_user(self.time_keeper)
        seen = Line.search([('external_id', '=', self.day.id)])
        self.assertEqual(seen, self.worker_line)
        self.assertEqual(Line.search([('external_id', '=', self.day.id),
                                      ('employee_type', '!=', 'employee')]), seen)
        self.assertEqual(self.worker_line.with_user(self.time_keeper).employee_type, 'worker')

        # Made office staff: out of the time keeper's sight.
        self.worker.employee_type_id = self.office_type
        self.env.flush_all()
        self.assertFalse(Line.search([('external_id', '=', self.day.id)]))

    def test_head_office_button_opens_the_office_staff(self):
        action = self.day.with_context(line_filter='head_office').action_view_lines()
        self.assertEqual(self.env['construction.attendance.line'].search(action['domain']),
                         self.office_line)
