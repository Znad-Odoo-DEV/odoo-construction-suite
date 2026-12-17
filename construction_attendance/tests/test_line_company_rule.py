# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import TransactionCase, new_test_user, tagged

# A day of 2037: a database with real data has its own sheets on the days of 2026,
# and a date has one sheet only.
DAY = date(2037, 10, 13)

COUNTS = ('line_count', 'present_count', 'absent_count', 'on_leave_count')


@tagged('post_install', '-at_install', 'construction_attendance_company_rule')
class TestLineCompanyRule(TransactionCase):
    """A Construction HR Admin sees the attendance lines of the companies selected in
    the company switcher only. With every line visible (1, '=', 1), the Daily
    Attendance list read the employee of every line, and an absent
    worker of a company that was not selected stopped the list with an access
    error."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.company
        cls.company_b = cls.env['res.company'].create({'name': "CR Other Company"})
        worker_type = cls.env.ref('construction_payroll.employee_type_worker')
        cls.worker_a = cls.env['hr.employee'].create({
            'name': "CR Worker A", 'barcode': 'CRL370001',
            'employee_type_id': worker_type.id, 'company_id': cls.company_a.id})
        cls.worker_b = cls.env['hr.employee'].create({
            'name': "CR Worker B", 'barcode': 'CRL370002',
            'employee_type_id': worker_type.id, 'company_id': cls.company_b.id})
        # Both absent (a badge, no punch, a Tuesday): the absent count reads
        # the employee of each absent line.
        cls.day = cls.env['construction.attendance'].create({
            'name': "CR day", 'date': DAY, 'type': 'Regular Day',
            'line_ids': [
                (0, 0, {'employee_id': cls.worker_a.id, 'attendance_id': cls.worker_a.barcode}),
                (0, 0, {'employee_id': cls.worker_b.id, 'attendance_id': cls.worker_b.barcode}),
                (0, 0, {'attendance_id': 'CRL379999'}),
            ],
        })
        lines = cls.day.line_ids
        cls.line_a = lines.filtered(lambda l: l.employee_id == cls.worker_a)
        cls.line_b = lines.filtered(lambda l: l.employee_id == cls.worker_b)
        cls.orphan_line = lines - cls.line_a - cls.line_b
        both = cls.company_a | cls.company_b
        cls.hr_admin = new_test_user(
            cls.env, 'cr_hr_admin',
            'base.group_user,hr.group_hr_user,construction_attendance.group_construction_hr_admin',
            company_id=cls.company_a.id, company_ids=[(6, 0, both.ids)])
        cls.env.flush_all()

    def _as_admin(self, companies):
        return self.env['construction.attendance'].with_user(self.hr_admin).with_context(
            allowed_company_ids=companies.ids)

    def test_setup(self):
        self.assertTrue(self.line_b.absent, "the case needs an absent line of company B")
        self.assertEqual(self.line_b.company_id, self.company_b)
        self.assertFalse(self.orphan_line.company_id)

    def test_list_opens_with_one_company_selected(self):
        """The Daily Attendance list, as the web client reads it, with company
        A alone selected: no access error, and the counts are company A's
        line and the line with no employee."""
        result = self._as_admin(self.company_a).web_search_read(
            domain=[('id', '=', self.day.id)],
            specification={name: {} for name in COUNTS})
        record = result['records'][0]
        self.assertEqual(record['line_count'], 2)
        self.assertEqual(record['absent_count'], 1)

    def test_lines_follow_the_selected_companies(self):
        Line = self.env['construction.attendance.line'].with_user(self.hr_admin)
        domain = [('external_id', '=', self.day.id)]
        self.assertEqual(
            Line.with_context(allowed_company_ids=self.company_a.ids).search(domain),
            self.line_a | self.orphan_line)
        self.assertEqual(
            Line.with_context(allowed_company_ids=self.company_b.ids).search(domain),
            self.line_b | self.orphan_line)
        both = self.company_a | self.company_b
        self.assertEqual(
            Line.with_context(allowed_company_ids=both.ids).search(domain),
            self.day.line_ids)

    def test_all_companies_selected_count_everything(self):
        both = self.company_a | self.company_b
        record = self._as_admin(both).web_search_read(
            domain=[('id', '=', self.day.id)],
            specification={name: {} for name in COUNTS})['records'][0]
        self.assertEqual(record['line_count'], 3)
        self.assertEqual(record['absent_count'], 2)
