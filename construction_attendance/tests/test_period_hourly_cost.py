# -*- coding: utf-8 -*-
"""A timesheet hour costs the employee's salary of its own period: the rate is
worked out from the contract version valid on the line's date,
round(gross / 30 / hours per day, 2), and not from the rate of today. A version
with no salary falls back to the employee's hourly cost.
"""
from datetime import date

from odoo.tests import TransactionCase, tagged

from ..models.construction_attendance_timesheet import OVERTIME_SUFFIX, TIMESHEET_TAG

MARCH = date(2026, 3, 10)      # a Tuesday, version 1
AUGUST = date(2026, 8, 11)     # a Tuesday, version 2
JANUARY_2027 = date(2027, 1, 12)  # a Tuesday, version 3 (no salary)
FALLBACK_RATE = 7.77


def _set_hourly_cost(employee, rate):
    """Give the employee an hourly cost of their own, after the salary.

    Odoo works the gross salary out again at the next flush, and a rule of the
    database ("Construction: Hourly cost from gross salary") then writes the hourly
    cost from it, over the one set here: flush before, so the rule has run."""
    employee.env.flush_all()
    employee.hourly_cost = rate
    employee.env.flush_all()


@tagged('post_install', '-at_install', 'construction_attendance_timesheet')
class TestPeriodHourlyCost(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({'construction_ot_factor_regular': 1.25,
                           'construction_ot_factor_off': 1.5,
                           'construction_weekly_off_day': '4'})
        cls.calendar = cls.env['resource.calendar'].create({
            'name': "Period cost 8 h", 'hours_per_day': 8.0})
        cls.project = cls.env['project.project'].create({'name': "Period Cost Site"})
        cls.employee = cls.env['hr.employee'].create({
            'name': "Period Cost Mason",
            'resource_calendar_id': cls.calendar.id})
        first = cls.employee._get_version(date(2026, 1, 1))
        first.write({'date_version': date(2026, 1, 1), 'wage': 3000.0,
                     'resource_calendar_id': cls.calendar.id})
        for day, wage in ((date(2026, 7, 1), 4500.0), (date(2027, 1, 1), 0.0)):
            version = cls.employee.create_version({'date_version': day})
            version.write({'wage': wage, 'resource_calendar_id': cls.calendar.id})
            for fname in ('l10n_ae_housing_allowance',
                          'l10n_ae_transportation_allowance',
                          'l10n_ae_other_allowances'):
                if fname in version._fields:
                    version[fname] = 0.0
        for fname in ('l10n_ae_housing_allowance',
                      'l10n_ae_transportation_allowance',
                      'l10n_ae_other_allowances'):
            if fname in first._fields:
                first[fname] = 0.0
        _set_hourly_cost(cls.employee, FALLBACK_RATE)

    def _line(self, day, name="Concrete pour", hours=2.0):
        return self.env['account.analytic.line'].create({
            'name': name, 'project_id': self.project.id,
            'employee_id': self.employee.id, 'date': day, 'unit_amount': hours,
        })

    def _cost(self, hours, rate, factor=1.0):
        return self.company.currency_id.round(hours * rate * factor)

    def test_line_costs_the_salary_of_its_date(self):
        march = self._line(MARCH)
        august = self._line(AUGUST)
        self.assertAlmostEqual(march.amount, -self._cost(2.0, round(3000 / 30 / 8, 2)), places=2)
        self.assertAlmostEqual(august.amount, -self._cost(2.0, round(4500 / 30 / 8, 2)), places=2)

    def test_overtime_factor_comes_on_top(self):
        overtime = self._line(AUGUST, name=TIMESHEET_TAG + " Mason" + OVERTIME_SUFFIX)
        rate = round(4500 / 30 / 8, 2)
        self.assertAlmostEqual(overtime.amount, -self._cost(2.0, rate, 1.25), places=2)

    def test_version_without_salary_falls_back_to_hourly_cost(self):
        line = self._line(JANUARY_2027)
        self.assertAlmostEqual(line.amount, -self._cost(2.0, FALLBACK_RATE), places=2)

    def test_reprice_dry_run_reports_and_real_run_writes(self):
        line = self._line(AUGUST)
        expected = line.amount
        line.sudo().amount = -1.0      # priced at some old rate
        Line = self.env['account.analytic.line']
        args = (AUGUST, AUGUST)
        report = Line.construction_reprice_punched_hours(*args, punched_only=False)
        self.assertTrue(report['dry_run'])
        self.assertEqual(report['to_change'], 1)
        self.assertEqual(report['written'], 0)
        self.assertEqual(report['no_hourly_cost'], 0)
        self.assertEqual(line.amount, -1.0, "a dry run writes nothing")
        report = Line.construction_reprice_punched_hours(*args, dry_run=False, punched_only=False)
        self.assertEqual(report['written'], 1)
        self.assertAlmostEqual(line.amount, expected, places=2)


@tagged('post_install', '-at_install', 'construction_attendance_timesheet')
class TestPayslipHourlyCost(TransactionCase):
    """The payslip covering a line's date is the first source of its rate."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({'construction_ot_factor_regular': 1.25,
                           'construction_ot_factor_off': 1.5,
                           'construction_weekly_off_day': '4'})
        cls.calendar = cls.env['resource.calendar'].create({
            'name': "Payslip cost 8 h", 'hours_per_day': 8.0})
        cls.project = cls.env['project.project'].create({'name': "Payslip Cost Site"})
        cls.employee = cls.env['hr.employee'].create({
            'name': "Payslip Cost Mason", 'resource_calendar_id': cls.calendar.id})
        cls.version = cls.employee._get_version(date(2026, 1, 1))
        cls.version.write({'wage': 2400.0, 'resource_calendar_id': cls.calendar.id})
        for fname in ('l10n_ae_housing_allowance', 'l10n_ae_transportation_allowance',
                      'l10n_ae_other_allowances'):
            if fname in cls.version._fields:
                cls.version[fname] = 0.0
        _set_hourly_cost(cls.employee, FALLBACK_RATE)
        Payslip = cls.env['construction.payslip']
        for start, end, gross in (
                (date(2026, 1, 1), date(2026, 1, 31), 3000.0),
                (date(2026, 7, 1), date(2026, 7, 31), 4500.0)):
            slip = Payslip.create({
                'employee_id': cls.employee.id,
                'from_date': start, 'to_date': end})
            slip.write({'gross_salary': gross})
        # A payslip with no dates, for September, found by month and year.
        slip = Payslip.create({'employee_id': cls.employee.id,
                               'month': 'SEP', 'year': '2026'})
        slip.write({'gross_salary': 6000.0})
        states = dict(Payslip._fields['state'].selection)
        if 'cancel' in states:
            slip = Payslip.create({
                'employee_id': cls.employee.id, 'state': 'cancel',
                'from_date': date(2026, 10, 1), 'to_date': date(2026, 10, 31)})
            slip.write({'gross_salary': 9000.0})

    def _line(self, day, name="Concrete pour", hours=2.0):
        return self.env['account.analytic.line'].create({
            'name': name, 'project_id': self.project.id,
            'employee_id': self.employee.id, 'date': day, 'unit_amount': hours,
        })

    def _cost(self, hours, rate, factor=1.0):
        return self.company.currency_id.round(hours * rate * factor)

    def test_line_costs_the_payslip_of_its_date(self):
        self.assertAlmostEqual(self._line(date(2026, 1, 15)).amount,
                               -self._cost(2.0, round(3000 / 30 / 8, 2)), places=2)
        self.assertAlmostEqual(self._line(date(2026, 7, 15)).amount,
                               -self._cost(2.0, round(4500 / 30 / 8, 2)), places=2)

    def test_payslip_without_dates_is_found_by_month_and_year(self):
        self.assertAlmostEqual(self._line(date(2026, 9, 15)).amount,
                               -self._cost(2.0, round(6000 / 30 / 8, 2)), places=2)

    def test_cancelled_payslip_is_ignored(self):
        # October has only a cancelled payslip (when the state exists): the
        # version's 2400 prices the line.
        self.assertAlmostEqual(self._line(date(2026, 10, 15)).amount,
                               -self._cost(2.0, round(2400 / 30 / 8, 2)), places=2)

    def test_no_payslip_falls_back_to_version_then_hourly_cost(self):
        self.assertAlmostEqual(self._line(date(2026, 3, 10)).amount,
                               -self._cost(2.0, round(2400 / 30 / 8, 2)), places=2)
        self.version.wage = 0.0
        # the rule of the database prices the employee at the new salary, 0
        _set_hourly_cost(self.employee, FALLBACK_RATE)
        self.assertAlmostEqual(self._line(date(2026, 3, 11)).amount,
                               -self._cost(2.0, FALLBACK_RATE), places=2)

    def test_overtime_factor_on_top_of_the_payslip_rate(self):
        line = self._line(date(2026, 7, 14),
                          name=TIMESHEET_TAG + " Mason" + OVERTIME_SUFFIX)
        self.assertAlmostEqual(
            line.amount, -self._cost(2.0, round(4500 / 30 / 8, 2), 1.25), places=2)
