# -*- coding: utf-8 -*-
"""The dashboard's labour is the payroll booked on the project, draft or posted.

Construction Payroll (which needs Odoo's Enterprise payroll) is not installed here: its
salary journal is read through `_construction_payroll_journals`, which these tests
patch to give a journal of their own. The salary batch makes an entry in that
journal with the project's analytic account on its expense lines (a key
"<project>,<employee>" naming the project and the employee's account of
another plan); the tests make the same kind of entry by hand. A posted entry
is read on its analytic lines; a draft one, which has none yet, on its items
split by their distribution as posting will split them.

Timesheets: January 10 h; February 8 h on the 5th and 2 h of overtime on the
6th, at 10 an hour (100 in January, 80 + 25 = 105 in February).
"""
import unittest
from unittest.mock import patch

from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import SscStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestDashboardPayroll(SscStoreCase):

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
        # The employees' plan of the salary batch, and two more jobs.
        staff_plan = env['account.analytic.plan'].create(
            {'name': "Salaries & Wages (payroll test)"})
        cls.mason_account = env['account.analytic.account'].create({
            'name': "Mason (payroll test)", 'plan_id': staff_plan.id,
            'company_id': False})
        cls.villas_account, cls.depot_account = env[
            'account.analytic.account'].create([
                {'name': "Harbour Villas (payroll test)",
                 'plan_id': cls.analytic.plan_id.id, 'company_id': False},
                {'name': "Depot (payroll test)",
                 'plan_id': cls.analytic.plan_id.id, 'company_id': False}])

        # Another company of the group, with its own payroll journal.
        other = env['res.company'].create({'name': "Dune Builders (payroll test)"})
        env['account.chart.template']._load('generic_coa', other, install_demo=False)
        env.user.company_ids = [Command.link(other.id)]
        cls.other_company = other
        other_env = env(context=dict(env.context, allowed_company_ids=other.ids))
        cls.other_journal = other_env['account.journal'].create({
            'name': "Salaries Dune (payroll test)", 'code': 'TSAL',
            'type': 'general', 'company_id': other.id})
        cls.other_salaries = other_env['account.account'].create({
            'code': '610952', 'name': "Basic Salary Dune (payroll test)",
            'account_type': 'expense'})
        cls.other_payable = other_env['account.account'].create({
            'code': '210952', 'name': "Salaries Payable Dune (payroll test)",
            'account_type': 'liability_current'})

        cls.hr_user = new_test_user(
            env, 'payroll_dash_hr',
            'project.group_project_user,construction_project.group_project_manager,'
            'hr.group_hr_user,hr_timesheet.group_hr_timesheet_user',
            company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)])

    def setUp(self):
        super().setUp()
        # Both payroll journals, whatever the companies asked for: the entries
        # of a company the user is not working in must still stay out.
        journals = self.journal | self.other_journal
        patcher = patch.object(
            type(self.env['construction.project.dashboard']), '_construction_payroll_journals',
            lambda self, companies: journals)
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- helpers ------------------------------------------------------------

    def _timesheets(self, project=None):
        Line = self.env['account.analytic.line']
        for day, hours, name in (
                ('2026-01-20', 10.0, "[BIO] day"),
                ('2026-02-05', 8.0, "[BIO] day"),
                ('2026-02-06', 2.0, "[BIO] night - Overtime")):
            Line.create({'name': name, 'project_id': (project or self.project).id,
                         'employee_id': self.employee.id, 'unit_amount': hours,
                         'date': day})

    def _payroll(self, day, amount, analytic=None, post=True, other=False,
                 split=True, distribution=None):
        """A salary entry of `amount`, the expense charged to the analytic
        account (the project's, unless `split` is False: a payroll that does
        not split its staff by project), or by `distribution`; left in draft
        unless `post`."""
        analytic = analytic or self.analytic
        if distribution is None:
            distribution = {str(analytic.id): 100.0} if split else False
        env = (self.env(context=dict(self.env.context,
                                     allowed_company_ids=self.other_company.ids))
               if other else self.env)
        move = env['account.move'].create({
            'move_type': 'entry',
            'journal_id': (self.other_journal if other else self.journal).id,
            'date': day,
            'line_ids': [
                Command.create({
                    'name': "Basic", 'debit': amount,
                    'account_id': (self.other_salaries if other
                                   else self.salaries).id,
                    'analytic_distribution': distribution}),
                # The payable is what is owed, not a cost: even charged to the
                # project it is not labour.
                Command.create({
                    'name': "Net Salaries", 'credit': amount,
                    'account_id': (self.other_payable if other
                                   else self.payable).id,
                    'analytic_distribution': distribution}),
            ],
        })
        if post:
            move.action_post()
        return move

    def _data(self, date_to, user=None, project=None):
        self.env.flush_all()
        return self.env['construction.project.dashboard'].with_user(
            user or self.hr_user).get_dashboard_data(
                project_ids=[(project or self.project).id], date_to=date_to)

    @staticmethod
    def _months(data):
        return {m['month']: m for m in data['monthly']}

    # --- tests --------------------------------------------------------------

    def test_a_paid_month_is_the_payroll_booked_not_the_timesheets(self):
        self._timesheets()
        self._payroll('2026-01-31', 3000.0)
        data = self._data('2026-02-28')
        months = self._months(data)
        # January is paid: the 3000 the payroll booked, not 10 h x 10.
        self.assertEqual(months['2026-01']['labour'], 3000.0)
        self.assertFalse(months['2026-01']['labour_estimated'])
        # February is not paid yet: the timesheets, said to be estimated.
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertTrue(months['2026-02']['labour_estimated'])
        self.assertFalse(months['2025-12']['labour_estimated'])
        self.assertEqual(data['kpis']['labour_estimated_months'], ['2026-02'])
        # The S-curve's actual cost (the cost the CPI and EAC are read on).
        curve = {p['month']: p for p in data['s_curve']}
        self.assertEqual(curve['2026-01']['actual'], 3000.0)
        self.assertEqual(curve['2026-02']['actual'], 3105.0)
        # The Actual Cost card is the cost report's: labour stays out of it.
        self.assertEqual(data['kpis']['actual_cost'], 0.0)

    def test_a_draft_payroll_entry_counts_with_its_share(self):
        # February's payroll is made but not posted: 60% of it is this job's.
        self._timesheets()
        self._payroll('2026-02-28', 1000.0, post=False, distribution={
            str(self.analytic.id): 60.0, str(self.villas_account.id): 40.0})
        data = self._data('2026-02-28')
        months = self._months(data)
        self.assertEqual(months['2026-02']['labour'], 600.0)
        self.assertFalse(months['2026-02']['labour_estimated'])
        # January has no payroll entry at all: estimated.
        self.assertEqual(months['2026-01']['labour'], 100.0)
        self.assertEqual(data['kpis']['labour_estimated_months'], ['2026-01'])
        self.assertEqual(data['s_curve'][-1]['actual'], 700.0)

    def test_a_cancelled_payroll_entry_is_not_payroll(self):
        self._timesheets()
        self._payroll('2026-02-28', 5000.0, post=False).button_cancel()
        months = self._months(self._data('2026-02-28'))
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertTrue(months['2026-02']['labour_estimated'])

    def test_a_key_of_two_plans_counts_for_the_project_draft_or_posted(self):
        # The salary batch's key names the job and the employee at once: one
        # analytic line for both, counted once.
        self._timesheets()
        key = "%s,%s" % (self.analytic.id, self.mason_account.id)
        move = self._payroll('2026-02-28', 3000.0, post=False,
                             distribution={key: 100.0})
        months = self._months(self._data('2026-02-28'))
        self.assertEqual(months['2026-02']['labour'], 3000.0)
        self.assertFalse(months['2026-02']['labour_estimated'])
        move.action_post()
        months = self._months(self._data('2026-02-28'))
        self.assertEqual(months['2026-02']['labour'], 3000.0)

    def test_posted_and_draft_entries_of_one_month_add_up_once(self):
        # January's staff payroll is posted, its labour payroll still a draft.
        self._timesheets()
        self._payroll('2026-01-31', 3000.0)
        self._payroll('2026-01-31', 500.0, post=False)
        months = self._months(self._data('2026-02-28'))
        self.assertEqual(months['2026-01']['labour'], 3500.0)
        self.assertFalse(months['2026-01']['labour_estimated'])

    def test_a_draft_entry_reads_as_it_will_once_posted(self):
        # Thirds of 1000.01 do not round evenly: Odoo gives the last plan's
        # share the remainder and spreads the rounding error back; the draft
        # is split the same way, to the cent.
        move = self._payroll('2026-02-28', 1000.01, post=False, distribution={
            str(self.analytic.id): 33.33, str(self.villas_account.id): 33.33,
            str(self.depot_account.id): 33.34})
        draft = self._months(self._data('2026-02-28'))['2026-02']['labour']
        move.action_post()
        self.env.flush_all()
        booked = -sum(self.env['account.analytic.line'].search([
            ('move_line_id.move_id', '=', move.id),
            ('account_id', '=', self.analytic.id),
            ('general_account_id', '=', self.salaries.id)]).mapped('amount'))
        posted = self._months(self._data('2026-02-28'))['2026-02']['labour']
        self.assertEqual(posted, round(booked, 2))
        self.assertEqual(draft, posted)

    def test_a_reversed_payroll_entry_takes_its_cost_back(self):
        self._timesheets()
        move = self._payroll('2026-01-31', 3000.0)
        move._reverse_moves([{'date': '2026-01-31'}]).action_post()
        months = self._months(self._data('2026-02-28'))
        self.assertEqual(months['2026-01']['labour'], 0.0)
        self.assertFalse(months['2026-01']['labour_estimated'])

    def test_a_payroll_not_split_by_project_charges_nothing_to_it(self):
        # February's payroll is posted but names no project: what it booked on
        # the project is nothing, and the timesheets do not stand in for it
        # (they would count money another project may have been charged).
        self._timesheets()
        self._payroll('2026-02-28', 2000.0, split=False)
        data = self._data('2026-02-28')
        months = self._months(data)
        self.assertEqual(months['2026-02']['labour'], 0.0)
        self.assertFalse(months['2026-02']['labour_estimated'])
        # January has no payroll at all: estimated.
        self.assertEqual(months['2026-01']['labour'], 100.0)
        self.assertEqual(data['kpis']['labour_estimated_months'], ['2026-01'])

    def test_the_status_date_cuts_the_payroll(self):
        self._timesheets()
        self._payroll('2026-01-31', 3000.0)
        self._payroll('2026-02-28', 4000.0)
        # By the 15th there is no February payroll entry yet (it is dated the
        # 28th): it is estimated from the timesheets up to that day.
        data = self._data('2026-02-15')
        months = self._months(data)
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertTrue(months['2026-02']['labour_estimated'])
        self.assertEqual(data['s_curve'][-1]['actual'], 3105.0)
        self.assertEqual(data['kpis']['labour_estimated_months'], ['2026-02'])
        # By the end of the month it is.
        data = self._data('2026-02-28')
        months = self._months(data)
        self.assertEqual(months['2026-02']['labour'], 4000.0)
        self.assertFalse(months['2026-02']['labour_estimated'])
        self.assertEqual(data['s_curve'][-1]['actual'], 7000.0)
        self.assertEqual(data['kpis']['labour_estimated_months'], [])

    def test_another_companys_payroll_is_not_counted(self):
        # A yard both companies charge to (its analytic account has no
        # company): the other company's February payroll on it is not this
        # company's, and February stays estimated.
        shared = self.env['account.analytic.account'].create({
            'name': "Shared Yard", 'plan_id': self.analytic.plan_id.id,
            'company_id': False})
        yard = self.env['project.project'].create({
            'name': "Shared Yard", 'account_id': shared.id,
            'company_id': self.company.id})
        self._make_boq(yard)
        self._timesheets(yard)
        self._payroll('2026-02-28', 4000.0, analytic=shared, other=True)
        self._payroll('2026-02-28', 900.0, analytic=shared, other=True,
                      post=False)
        months = self._months(self._data('2026-02-28', project=yard))
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertTrue(months['2026-02']['labour_estimated'])
        # Its own payroll there is counted, posted or draft.
        self._payroll('2026-02-28', 1500.0, analytic=shared)
        self._payroll('2026-02-28', 250.0, analytic=shared, post=False)
        months = self._months(self._data('2026-02-28', project=yard))
        self.assertEqual(months['2026-02']['labour'], 1750.0)
        self.assertFalse(months['2026-02']['labour_estimated'])

    def test_a_user_who_may_not_read_labour_costs_gets_none(self):
        self._timesheets()
        self._payroll('2026-01-31', 3000.0)
        self._payroll('2026-02-28', 2000.0, post=False)
        engineer = new_test_user(
            self.env, 'payroll_dash_eng',
            'project.group_project_user,construction_project.group_project_engineer,'
            'hr_timesheet.group_hr_timesheet_user',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        data = self._data('2026-02-28', user=engineer)
        self.assertEqual(data['kpis']['labour_state'], 'denied')
        self.assertIsNone(data['kpis']['labour_estimated_months'])
        self.assertTrue(all(m['labour'] is None for m in data['monthly']))
        self.assertFalse(any(m['labour_estimated'] for m in data['monthly']))
        # Neither the payroll nor the timesheets reach the actual cost.
        self.assertEqual(data['s_curve'][-1]['actual'], 0.0)

    def test_without_a_payroll_journal_every_month_is_estimated(self):
        self._timesheets()
        self._payroll('2026-01-31', 3000.0)
        with patch.object(type(self.env['construction.project.dashboard']),
                          '_construction_payroll_journals',
                          lambda self, companies: self.env['account.journal']):
            data = self._data('2026-02-28')
        months = self._months(data)
        self.assertEqual(months['2026-01']['labour'], 100.0)
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertEqual(data['kpis']['labour_estimated_months'],
                         ['2026-01', '2026-02'])
