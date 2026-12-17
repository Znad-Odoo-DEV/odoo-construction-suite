# -*- coding: utf-8 -*-
"""Every timesheet hour carries what it costs: the hours at the
employee's hourly cost, overtime at the company's factor - Regular Days, or
Off Days on the weekly off day and on public holidays. A punched [BIO] line
and a line typed by hand are priced alike, and the lines written before with
no money are priced again by construction_reprice_punched_hours.

The company's factors and off day are set here, so the figures do not hang on
the database: 2 h at 5.83 is 11.66, 14.58 at 1.25 and 17.49 at 1.5.
"""
from datetime import date, datetime

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.construction_attendance_timesheet import OVERTIME_SUFFIX, TIMESHEET_TAG

# Days of 2037, whose calendar is 2026's (same weekdays): a database with real data
# has a sheet of its own on these days of 2026, and a date has one sheet only.
SUNDAY = date(2037, 9, 6)     # a working day
TUESDAY = date(2037, 9, 8)    # made a public holiday below
FRIDAY = date(2037, 9, 11)    # the weekly off day
# 05:00-14:00 UTC is 09:00-18:00 on the site (UTC+4)
CHECK_IN = datetime(2037, 9, 6, 5, 0)
CHECK_OUT = datetime(2037, 9, 6, 14, 0)
RATE = 5.83
OVERTIME_NAME = "Night shift" + OVERTIME_SUFFIX


@tagged('post_install', '-at_install', 'construction_attendance_timesheet')
class TestTimesheetLabourCost(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({'construction_ot_factor_regular': 1.25,
                           'construction_ot_factor_off': 1.5,
                           'construction_weekly_off_day': '4'})
        cls.project = cls.env['project.project'].create({'name': "Labour Cost Site"})
        Employee = cls.env['hr.employee']
        cls.mason = Employee.create({'name': "Labour Cost Mason"})
        cls.helper = Employee.create({'name': "Labour Cost Helper"})
        # After the create and its salary worked out (flush): a rule of the
        # database sets the hourly cost from the salary when either changes.
        cls.env.flush_all()
        cls.mason.hourly_cost = RATE
        cls.helper.hourly_cost = 0.0
        cls.env['construction.attendance'].create({
            'name': "Labour cost day", 'date': SUNDAY, 'type': 'Regular Day',
            'line_ids': [(0, 0, {
                'employee_id': employee.id,
                'project_id': cls.project.id,
                'first_punch': CHECK_IN,
                'last_punch': CHECK_OUT,
            }) for employee in (cls.mason, cls.helper)],
        })
        HrAttendance = cls.env['hr.attendance'].sudo()
        for employee in (cls.mason, cls.helper):
            attendance = HrAttendance.search([
                ('employee_id', '=', employee.id), ('check_in', '=', CHECK_IN)])
            if not attendance:
                attendance = HrAttendance.create({
                    'employee_id': employee.id,
                    'check_in': CHECK_IN, 'check_out': CHECK_OUT})
            cls.env.flush_all()
            # Two of the day's hours are overtime, whatever the overtime rules
            # of the database make of it.
            attendance.write({'overtime_hours': 2.0})

    def _run(self):
        self.env['construction.attendance'].construction_generate_timesheets(SUNDAY, SUNDAY)

    def _punched(self, employee):
        """(regular line, overtime line) the run wrote for the employee."""
        lines = self.env['account.analytic.line'].sudo().search([
            ('employee_id', '=', employee.id), ('date', '=', SUNDAY),
            ('name', '=like', TIMESHEET_TAG + '%')])
        overtime = lines.filtered(lambda line: line.name.endswith(OVERTIME_SUFFIX))
        return lines - overtime, overtime

    def _typed(self, day=SUNDAY, name="Concrete pour", **vals):
        # sudo: these tests price lines on punched days, which a user may not type
        return self.env['account.analytic.line'].sudo().create(dict({
            'name': name, 'project_id': self.project.id,
            'employee_id': self.mason.id, 'date': day, 'unit_amount': 2.0,
        }, **vals))

    def _cost(self, hours, factor=1.0):
        return self.company.currency_id.round(hours * RATE * factor)

    # ------------------------------------------------------------------
    # the punches' run
    # ------------------------------------------------------------------
    def test_punched_hours_carry_their_cost(self):
        self._run()
        regular, overtime = self._punched(self.mason)
        self.assertEqual(len(regular), 1)
        self.assertEqual(len(overtime), 1)
        self.assertEqual(overtime.unit_amount, 2.0)
        # 2 h at 5.83 cost 11.66 at the plain rate; overtime costs 14.58.
        self.assertAlmostEqual(overtime.amount, -14.58, places=2)
        self.assertAlmostEqual(regular.amount, -self._cost(regular.unit_amount),
                               places=2)
        # On the project's analytic account, where Project Profitability and
        # the analytic reports read it.
        self.assertEqual(overtime.account_id, self.project.account_id)
        # A re-run writes the same money again.
        amounts = sorted((regular | overtime).mapped('amount'))
        self._run()
        regular, overtime = self._punched(self.mason)
        self.assertEqual(sorted((regular | overtime).mapped('amount')), amounts)

    def test_hours_without_an_hourly_cost_cost_nothing(self):
        self._run()
        regular, overtime = self._punched(self.helper)
        self.assertTrue(regular and overtime, "the hours are written all the same")
        self.assertEqual((regular | overtime).mapped('amount'), [0.0, 0.0])
        typed = self._typed(employee_id=self.helper.id, name=OVERTIME_NAME)
        self.assertEqual(typed.amount, 0.0)

    # ------------------------------------------------------------------
    # lines typed by hand
    # ------------------------------------------------------------------
    def test_a_typed_overtime_line_takes_the_factor(self):
        plain = self._typed()
        self.assertAlmostEqual(plain.amount, -11.66, places=2)
        named = self._typed(name=OVERTIME_NAME)
        self.assertAlmostEqual(named.amount, -14.58, places=2)
        # Naming a line overtime, or naming it back, prices it again, as a
        # change of hours does.
        plain.write({'name': OVERTIME_NAME})
        self.assertAlmostEqual(plain.amount, -14.58, places=2)
        plain.write({'name': "Concrete pour"})
        self.assertAlmostEqual(plain.amount, -11.66, places=2)
        named.write({'unit_amount': 4.0})
        self.assertAlmostEqual(named.amount, -self._cost(4.0, 1.25), places=2)
        # A new description that keeps it overtime keeps its price.
        named.write({'name': "Late pour" + OVERTIME_SUFFIX})
        self.assertAlmostEqual(named.amount, -self._cost(4.0, 1.25), places=2)

    def test_overtime_on_the_off_day_and_on_a_public_holiday(self):
        friday = self._typed(day=FRIDAY, name=OVERTIME_NAME)
        self.assertAlmostEqual(friday.amount, -17.49, places=2)
        # An hour that is not overtime costs the plain rate on any day.
        self.assertAlmostEqual(self._typed(day=FRIDAY).amount, -11.66, places=2)
        # A public holiday of the company (Odoo's own, no resource), the local
        # day at UTC+4.
        self.env['resource.calendar.leaves'].create({
            'name': "Labour Cost Holiday", 'company_id': self.company.id,
            'calendar_id': False, 'resource_id': False,
            'date_from': datetime(2037, 9, 7, 20, 0),
            'date_to': datetime(2037, 9, 8, 19, 59, 59)})
        holiday = self._typed(day=TUESDAY, name=OVERTIME_NAME)
        self.assertAlmostEqual(holiday.amount, -17.49, places=2)
        # The factors are the company's settings, not a number of the code.
        self.company.construction_ot_factor_off = 2.0
        self.assertAlmostEqual(
            self._typed(day=FRIDAY, name=OVERTIME_NAME).amount,
            -self._cost(2.0, 2.0), places=2)

    # ------------------------------------------------------------------
    # the lines written before with no money
    # ------------------------------------------------------------------
    def test_reprice_punched_hours(self):
        Line = self.env['account.analytic.line']
        self._run()
        # The database's own [BIO] lines of the day are in the period too: the
        # figures are read against what the fresh run left.
        base = Line.construction_reprice_punched_hours(SUNDAY, SUNDAY)
        self.assertEqual(base['to_change'], 0, "a fresh run leaves nothing to price")
        regular, overtime = self._punched(self.mason)
        mine = regular | overtime
        cost = -sum(mine.mapped('amount'))
        self.assertAlmostEqual(cost, self._cost(regular.unit_amount) + 14.58, places=2)
        # The lines as earlier runs wrote them: no money. Writing the
        # amount alone does not make Odoo price them again.
        mine.write({'amount': 0.0})
        self.assertEqual(mine.mapped('amount'), [0.0, 0.0])

        report = Line.construction_reprice_punched_hours(SUNDAY, SUNDAY)
        self.assertTrue(report['dry_run'])
        self.assertEqual(report['lines'], base['lines'])
        self.assertEqual(report['overtime_lines'], base['overtime_lines'])
        self.assertGreaterEqual(report['overtime_lines'], 2)
        self.assertGreaterEqual(report['no_hourly_cost'], 2, "the helper's two lines")
        self.assertEqual(report['to_change'], 2)
        self.assertEqual(report['written'], 0)
        self.assertAlmostEqual(report['cost_after'], base['cost_after'], places=2)
        self.assertAlmostEqual(report['cost_before'], base['cost_after'] - cost,
                               places=2)
        self.assertEqual(mine.mapped('amount'), [0.0, 0.0], "a dry run writes nothing")

        report = Line.construction_reprice_punched_hours(SUNDAY, SUNDAY, dry_run=False)
        self.assertFalse(report['dry_run'])
        self.assertEqual(report['written'], 2)
        self.assertAlmostEqual(overtime.amount, -14.58, places=2)
        self.assertAlmostEqual(-sum(mine.mapped('amount')), cost, places=2)
        # Run again: nothing left to change.
        report = Line.construction_reprice_punched_hours(SUNDAY, SUNDAY, dry_run=False)
        self.assertEqual(report['to_change'], 0)
        self.assertEqual(report['written'], 0)
        self.assertEqual(report['cost_before'], report['cost_after'])

        # A line typed by hand is taken only when asked for.
        typed = self._typed(name=OVERTIME_NAME)
        typed.write({'amount': 0.0})
        self.assertEqual(
            Line.construction_reprice_punched_hours(SUNDAY, SUNDAY)['to_change'], 0)
        everything = Line.construction_reprice_punched_hours(
            SUNDAY, SUNDAY, dry_run=False, punched_only=False)
        self.assertGreaterEqual(everything['to_change'], 1)
        self.assertAlmostEqual(typed.amount, -14.58, places=2)

    def test_only_an_administrator_reprices(self):
        clerk = new_test_user(self.env, 'labour_cost_clerk',
                              'base.group_user,hr_timesheet.group_hr_timesheet_user')
        self._run()
        with self.assertRaises(AccessError):
            self.env['account.analytic.line'].with_user(clerk).construction_reprice_punched_hours(
                SUNDAY, SUNDAY, dry_run=False)
