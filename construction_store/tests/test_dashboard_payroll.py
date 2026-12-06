# -*- coding: utf-8 -*-
"""The dashboard's labour is what the timesheets cost, in every month, and
nothing else: the salary entry charges no project (Construction Payroll), and
an entry that still names the project is not read as labour.

Timesheets: January 10 h; February 8 h on the 5th and 2 h of overtime on the
6th, at 10 an hour (100 in January, 80 + 25 = 105 in February). That cost is
the analytic amount the lines carry; the tests write it as Construction Attendance
prices it, so they read the same with or without that module.
"""
import unittest

from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestDashboardPayroll(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        if 'employee_id' not in env['account.analytic.line']._fields:
            raise unittest.SkipTest("Timesheets are not installed.")
        cls.journal = env['account.journal'].create({
            'name': "Salaries (payroll test)", 'code': 'TSAL',
            'type': 'general', 'company_id': cls.company.id})
        cls.salaries = env['account.account'].create({
            'code': '610951', 'name': "Basic Salary (payroll test)",
            'account_type': 'expense'})
        cls.payable = env['account.account'].create({
            'code': '210951', 'name': "Salaries Payable (payroll test)",
            'account_type': 'liability_current'})
        cls.employee = env['hr.employee'].create({
            'name': "Mason (payroll test)", 'hourly_cost': 10.0,
            'company_id': cls.company.id})
        cls.hr_user = new_test_user(
            env, 'payroll_dash_hr',
            'project.group_project_user,construction_project.group_project_manager,'
            'hr.group_hr_user,hr_timesheet.group_hr_timesheet_user',
            company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)])

    def _timesheets(self):
        Line = self.env['account.analytic.line']
        for day, hours, name, cost in (
                ('2026-01-20', 10.0, "[BIO] day", 100.0),
                ('2026-02-05', 8.0, "[BIO] day", 80.0),
                ('2026-02-06', 2.0, "[BIO] night - Overtime", 25.0)):
            Line.create({'name': name, 'project_id': self.project.id,
                         'employee_id': self.employee.id, 'unit_amount': hours,
                         'date': day}).write({'amount': -cost})

    def _payroll(self, day, amount, post=True):
        """A salary entry of `amount` charged to the project's analytic
        account, as the salary batch made it up to Construction Payroll 1.118."""
        distribution = {str(self.analytic.id): 100.0}
        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.journal.id, 'date': day,
            'line_ids': [
                Command.create({'name': "Basic", 'debit': amount,
                                'account_id': self.salaries.id,
                                'analytic_distribution': distribution}),
                Command.create({'name': "Net Salaries", 'credit': amount,
                                'account_id': self.payable.id}),
            ],
        })
        if post:
            move.action_post()
        return move

    def _data(self, date_to, user=None):
        self.env.flush_all()
        return self.env['construction.project.dashboard'].with_user(
            user or self.hr_user).get_dashboard_data(
                project_ids=[self.project.id], date_to=date_to)

    @staticmethod
    def _months(data):
        return {m['month']: m for m in data['monthly']}

    def test_every_month_is_what_the_timesheets_cost(self):
        self._timesheets()
        # A salary entry still charged to the project, posted or draft, is
        # not labour on the dashboard: the timesheets are.
        self._payroll('2026-01-31', 3000.0)
        self._payroll('2026-02-28', 500.0, post=False)
        data = self._data('2026-02-28')
        months = self._months(data)
        self.assertEqual(months['2026-01']['labour'], 100.0)
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertEqual(months['2025-12']['labour'], 0.0)
        self.assertNotIn('labour_estimated', months['2026-02'])
        self.assertNotIn('labour_estimated_months', data['kpis'])
        # The S-curve's actual cost (the cost the CPI and EAC are read on) and
        # the Actual Cost card say the same labour.
        curve = {p['month']: p for p in data['s_curve']}
        self.assertEqual(curve['2026-01']['actual'], 100.0)
        self.assertEqual(curve['2026-02']['actual'], 205.0)
        self.assertEqual(data['kpis']['actual_labour'], 205.0)
        self.assertEqual(data['kpis']['actual_cost'], 205.0)

    def test_the_status_date_cuts_the_timesheets(self):
        self._timesheets()
        data = self._data('2026-02-05')
        # By the 5th: January's 100 and February's first 80, no overtime.
        self.assertEqual(self._months(data)['2026-02']['labour'], 80.0)
        self.assertEqual(data['s_curve'][-1]['actual'], 180.0)
        # The card is the whole job, as the cost report's actuals are.
        self.assertEqual(data['kpis']['actual_labour'], 205.0)

    def test_a_user_who_may_not_read_labour_costs_gets_none(self):
        self._timesheets()
        engineer = new_test_user(
            self.env, 'payroll_dash_eng',
            'project.group_project_user,construction_project.group_project_engineer,'
            'hr_timesheet.group_hr_timesheet_user',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        data = self._data('2026-02-28', user=engineer)
        self.assertEqual(data['kpis']['labour_state'], 'denied')
        self.assertTrue(all(m['labour'] is None for m in data['monthly']))
        # The timesheets reach no cost.
        self.assertEqual(data['s_curve'][-1]['actual'], 0.0)
        self.assertEqual(data['kpis']['actual_cost'], 0.0)
        self.assertIsNone(data['kpis']['actual_labour'])
