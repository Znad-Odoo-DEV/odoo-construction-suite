# -*- coding: utf-8 -*-
from datetime import date, datetime

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.construction_attendance_timesheet import OVERTIME_SUFFIX, TIMESHEET_TAG

# Days of 2037, whose calendar is 2026's (same weekdays): a database with real data
# has a sheet of its own on these days of 2026, and a date has one sheet only.
DAY = date(2037, 9, 6)
FREE_DAY = date(2037, 9, 7)
# UTC; the site is UTC+4, so both stays fall on the same local day
FIRST_IN, FIRST_OUT = datetime(2037, 9, 6, 4, 0), datetime(2037, 9, 6, 8, 0)
SECOND_IN, SECOND_OUT = datetime(2037, 9, 6, 9, 0), datetime(2037, 9, 6, 13, 0)


@tagged('post_install', '-at_install', 'construction_attendance_timesheet')
class TestBioGuards(TransactionCase):
    """Every punch of a day counts, overtime is never negative, extra hours
    wait for the manager where the company asks for it, and nobody types the
    hours of a day the machine already has."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Bio Guard Site"})
        cls.employee = cls.env['hr.employee'].create({'name': "Bio Guard Worker"})
        # Hours are typed by a user who keeps everybody's timesheets. Not by
        # the tests' own superuser: like the generator, sudo is never refused.
        cls.clerk = new_test_user(
            cls.env, 'bio_guard_clerk',
            'base.group_user,hr_timesheet.group_hr_timesheet_approver')
        cls.env['construction.attendance'].create({
            'name': "Bio guard day", 'date': DAY, 'type': 'Regular Day',
            'line_ids': [(0, 0, {
                'employee_id': cls.employee.id, 'project_id': cls.project.id,
                'first_punch': FIRST_IN, 'last_punch': SECOND_OUT})],
        })
        Att = cls.env['hr.attendance'].sudo()
        cls.att1 = Att.search([('employee_id', '=', cls.employee.id),
                               ('check_in', '=', FIRST_IN)]) or Att.create({
            'employee_id': cls.employee.id, 'check_in': FIRST_IN, 'check_out': FIRST_OUT})
        cls.att2 = Att.search([('employee_id', '=', cls.employee.id),
                               ('check_in', '=', SECOND_IN)]) or Att.create({
            'employee_id': cls.employee.id, 'check_in': SECOND_IN, 'check_out': SECOND_OUT})
        cls.env.flush_all()

    def _set(self, overtime1, overtime2=0.0, validated1=0.0, validated2=0.0):
        self.att1.write({'overtime_hours': overtime1, 'validated_overtime_hours': validated1})
        self.att2.write({'overtime_hours': overtime2, 'validated_overtime_hours': validated2})

    def _run(self):
        self.env['construction.attendance'].construction_generate_timesheets(DAY, DAY)

    def _hours(self):
        lines = self.env['account.analytic.line'].sudo().search([
            ('employee_id', '=', self.employee.id), ('date', '=', DAY),
            ('name', '=like', TIMESHEET_TAG + '%')])
        overtime = sum(l.unit_amount for l in lines if l.name.endswith(OVERTIME_SUFFIX))
        return sum(l.unit_amount for l in lines) - overtime, overtime

    def _typed(self, day=DAY, **vals):
        return self.env['account.analytic.line'].with_user(self.clerk).create(dict({
            'name': "Typed", 'project_id': self.project.id,
            'employee_id': self.employee.id, 'date': day, 'unit_amount': 2.0,
        }, **vals))

    def test_two_attendances_are_summed(self):
        self._set(0.0)
        self._run()
        regular, overtime = self._hours()
        self.assertAlmostEqual(regular, self.att1.worked_hours + self.att2.worked_hours, places=2)
        self.assertAlmostEqual(regular, 8.0, places=2)
        self.assertEqual(overtime, 0.0)

    def test_overtime_of_both_stays_is_summed(self):
        self._set(1.0, 0.5)
        self._run()
        regular, overtime = self._hours()
        self.assertAlmostEqual(overtime, 1.5, places=2)
        self.assertAlmostEqual(regular, 6.5, places=2)

    def test_negative_overtime_counts_as_zero(self):
        self._set(-1.5)
        self._run()
        regular, overtime = self._hours()
        self.assertEqual(overtime, 0.0)
        self.assertAlmostEqual(regular, 8.0, places=2)

    def test_only_validated_overtime_when_a_manager_validates(self):
        self.employee.company_id.sudo().attendance_overtime_validation = 'by_manager'
        self._set(2.0, 1.0, validated1=0.5)
        self._run()
        regular, overtime = self._hours()
        self.assertAlmostEqual(overtime, 0.5, places=2)
        self.assertAlmostEqual(regular, 7.5, places=2)
        # without validation the whole overtime counts
        self.employee.company_id.sudo().attendance_overtime_validation = 'no_validation'
        self._run()
        self.assertAlmostEqual(self._hours()[1], 3.0, places=2)

    def test_typed_hours_refused_on_a_punched_day(self):
        with self.assertRaises(UserError):
            self._typed()
        free = self._typed(day=FREE_DAY)
        with self.assertRaises(UserError):
            free.write({'date': DAY})
        free.write({'unit_amount': 3.0})  # nothing punched that day: allowed

    def test_typed_hours_allowed_without_attendance(self):
        self.assertTrue(self._typed(day=FREE_DAY))

    def test_time_off_line_is_allowed(self):
        if 'global_leave_id' not in self.env['account.analytic.line']._fields:
            self.skipTest("project_timesheet_holidays is not installed")
        leave = self.env['resource.calendar.leaves'].sudo().create({
            'name': "Bio guard holiday",
            'date_from': datetime(2037, 9, 5, 20, 0),
            'date_to': datetime(2037, 9, 6, 20, 0)})
        line = self._typed(global_leave_id=leave.id)
        self.assertTrue(line)

    def test_sudo_is_allowed(self):
        line = self.env['account.analytic.line'].sudo().create({
            'name': "Typed", 'project_id': self.project.id,
            'employee_id': self.employee.id, 'date': DAY, 'unit_amount': 1.0})
        self.assertTrue(line)

    def test_the_generator_writes_on_a_punched_day(self):
        self._set(0.0)
        self._run()
        self.assertAlmostEqual(self._hours()[0], 8.0, places=2)
