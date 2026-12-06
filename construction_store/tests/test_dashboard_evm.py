# -*- coding: utf-8 -*-
"""The dashboard's earned value block, and the S-curve.

Earned value reads the approved measurements (construction_progress) and the baseline
programme (construction_planning) softly, so these tests run only where both are
installed. One job: items 3.01 (900 x 60) and 3.02 (500 x 30), 69000 in all.
January: 100 of 3.01 measured (6000); February: 100 of 3.01 and 100 of
3.02 (9000). Programme: A (40%) in January, B (60%) from 1 February to 31
March. 500 of sand is issued on 10 February.
"""
import unittest
from datetime import datetime
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase
from ..models import construction_project_dashboard as dashboard

TOTAL = 69000.0
# The programme is worth its share of the budget cost (50500: 900 x 45 and
# 500 x 20): A (40%) is fully planned in January, B (60%) from 1 Feb to 31 Mar.
BUDGET = 50500.0
PLANNED_FEB = 0.4 * BUDGET + 0.6 * BUDGET * 28 / 59
# What the measurements are worth at the budget rates: January 100 of 3.01
# (4500); February 100 of 3.01 and 100 of 3.02 (4500 + 2000).
EARNED_JAN = 4500.0
EARNED_FEB = 11000.0


@tagged('post_install', '-at_install', 'construction_store')
class TestDashboardEvm(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        if ('construction.progress.period' not in env
                or 'construction.programme' not in env):
            raise unittest.SkipTest(
                "Earned value needs construction_progress and construction_planning.")
        users = dict(company_id=cls.company.id,
                     company_ids=[Command.set(cls.company.ids)])
        timesheets = env.ref(
            'hr_timesheet.group_hr_timesheet_user', raise_if_not_found=False)
        # The user of the figures: sees the budget and the labour money.
        cls.boss = new_test_user(
            env, 'evm_boss',
            'project.group_project_user,construction_project.group_project_manager,'
            'hr.group_hr_user' + (
                ',hr_timesheet.group_hr_timesheet_user' if timesheets else ''),
            **users)
        cls.manager = new_test_user(
            env, 'evm_manager',
            'project.group_project_user,construction_project.group_project_manager',
            **users)
        cls.reader = new_test_user(
            env, 'evm_reader',
            'project.group_project_user,construction_project.group_project_reader',
            **users)
        cls.a1 = cls.item_block
        cls.a2 = cls.item_plaster
        Period = env['construction.progress.period'].with_user(cls.manager)
        for date_from, date_to, quantities in (
                ('2026-01-01', '2026-01-31', {cls.a1: 100.0}),
                ('2026-02-01', '2026-02-28', {cls.a1: 100.0, cls.a2: 100.0})):
            period = Period.create({
                'project_id': cls.project.id, 'boq_id': cls.boq.id,
                'date_from': date_from, 'date_to': date_to,
                'line_ids': [Command.create({
                    'boq_line_id': item.id, 'quantity': quantity})
                    for item, quantity in quantities.items()],
            })
            period.action_submit()
            period.action_approve()
        programme = env['construction.programme'].with_user(cls.manager).create({
            'project_id': cls.project.id, 'boq_id': cls.boq.id,
            'activity_ids': [
                Command.create({'name': "A", 'date_start': '2026-01-01',
                                'date_finish': '2026-01-31'}),
                Command.create({'name': "B", 'date_start': '2026-02-01',
                                'date_finish': '2026-03-31'}),
            ],
        })
        programme.action_set_baseline()
        first, second = programme.activity_ids.sorted('name')
        first.weight, second.weight = 40.0, 60.0
        cls.sand = env['product.product'].create({
            'name': "Sand (evm test)", 'is_storable': True,
            'categ_id': cls.category.id, 'uom_id': cls.units.id,
            'standard_price': 10.0})
        cls._put_in_stock(cls.sand, 100.0)
        picking = ConstructionStoreCase._consumption(
            cls, quantity=50.0, item=cls.a1, product=cls.sand)
        picking.button_validate()
        picking.move_ids.write({'date': datetime(2026, 2, 10, 9, 0)})
        env.flush_all()

    def _data(self, user=None, **kwargs):
        kwargs.setdefault('project_ids', [self.project.id])
        model = self.env['construction.project.dashboard']
        return model.with_user(user or self.boss).get_dashboard_data(**kwargs)

    def test_earned_planned_and_the_indexes_on_the_cost_basis(self):
        kpis = self._data(date_to='2026-02-28')['kpis']
        self.assertEqual(kpis['evm_basis'], 'cost')
        # EV = measured quantity x the budget rate; AC = the 500 of sand.
        self.assertEqual(kpis['earned_value'], EARNED_FEB)
        self.assertEqual(kpis['planned_value'], round(PLANNED_FEB, 2))
        self.assertEqual(kpis['bac'], BUDGET)
        self.assertEqual(kpis['cpi'], round(EARNED_FEB / 500.0, 2))
        self.assertEqual(kpis['spi'], round(EARNED_FEB / PLANNED_FEB, 2))
        self.assertEqual(kpis['eac'], round(BUDGET / (EARNED_FEB / 500.0), 2))
        # What the client sees: what the measurements bill, of the bill.
        self.assertEqual(kpis['earned_value_selling'], 15000.0)
        self.assertEqual(kpis['progress_pct'], round(15000.0 * 100 / TOTAL, 1))
        # Margin to date = what they bill less what the work has cost.
        self.assertEqual(kpis['margin_to_date'], 15000.0 - 500.0)

    def test_expected_loss_alert_when_the_eac_exceeds_the_contract(self):
        data = self._data(date_to='2026-02-28')
        self.assertNotIn('expected_loss', {a['key'] for a in data['alerts']})
        original = dashboard.ConstructionProjectDashboard._construction_cost_by_month

        def costly(model, *args, **kwargs):
            cost = original(model, *args, **kwargs)
            return {k: v * 1000.0 for k, v in cost.items()}

        with patch.object(dashboard.ConstructionProjectDashboard, '_construction_cost_by_month',
                          costly):
            data = self._data(date_to='2026-02-28')
            reader = self._data(self.reader, date_to='2026-02-28')
        eac = data['kpis']['eac']
        self.assertGreater(eac, TOTAL)
        alert = {a['key']: a for a in data['alerts']}['expected_loss']
        self.assertEqual(alert['level'], 'danger')
        self.assertIn("Expected loss", alert['label'])
        self.assertIn(f"{eac - TOTAL:,.2f}", alert['label'])
        self.assertIn("IAS 37", alert['help'])
        self.assertEqual(alert['action']['res_model'], 'project.project')
        self.assertEqual(alert['action']['domain'],
                         [('id', 'in', [self.project.id])])
        self.assertEqual(data['alerts'][0]['key'], 'expected_loss')
        # Who gets no EAC gets no alert.
        self.assertIsNone(reader['kpis']['eac'])
        self.assertNotIn('expected_loss', {a['key'] for a in reader['alerts']})

    def test_status_date_cuts_what_was_earned_and_what_it_cost(self):
        data = self._data(date_to='2026-01-31')
        kpis = data['kpis']
        self.assertEqual(kpis['earned_value'], EARNED_JAN)
        self.assertEqual(kpis['planned_value'], 20200.0)
        self.assertEqual(kpis['spi'], round(EARNED_JAN / 20200.0, 2))
        self.assertIsNone(kpis['eac'])
        self.assertEqual(kpis['margin_to_date'], 6000.0)
        # Nothing was issued by the end of January: no cost to compare with,
        # so no index (and no division by zero), although the cost report
        # still shows the 500 of the whole job.
        self.assertIsNone(kpis['cpi'])
        self.assertEqual(kpis['actual_cost'], 500.0)

    def test_without_an_end_date_every_approved_measurement_counts(self):
        """An approved measurement is work done by the day it was approved,
        whatever day its period ends: with no end date the dashboard reads
        what the project form reads; an end date still cuts at it."""
        today = fields.Date.today()
        period = self.env['construction.progress.period'].with_user(self.manager).create({
            'project_id': self.project.id, 'boq_id': self.boq.id,
            'date_from': today, 'date_to': today + relativedelta(days=30),
            'line_ids': [Command.create({
                'boq_line_id': self.a2.id, 'quantity': 50.0})],
        })
        period.action_submit()
        period.action_approve()
        # 6000 + 9000 before, and 50 of 3.02 at 30 (1500), its period not over
        kpis = self._data()['kpis']
        self.assertEqual(kpis['earned_value_selling'], 16500.0)
        self.assertEqual(kpis['earned_value'], EARNED_FEB + 50 * 20.0)
        self.project.invalidate_recordset()
        self.assertEqual(self.project.construction_amount_earned, 16500.0)
        self.assertEqual(kpis['progress_pct'],
                         round(self.project.construction_percent_complete, 1))
        cut = self._data(date_to=fields.Date.to_string(today))['kpis']
        self.assertEqual(cut['earned_value_selling'], 15000.0)

    def test_s_curve(self):
        curve = self._data(date_to='2026-02-28')['s_curve']
        self.assertEqual(len(curve), 12)
        self.assertEqual(curve[-1]['month'], '2026-02')
        self.assertEqual(curve[-2]['month'], '2026-01')
        january, february = curve[-2], curve[-1]
        self.assertEqual(january['earned'], EARNED_JAN)
        self.assertEqual(january['planned'], 20200.0)
        self.assertEqual(january['actual'], 0.0)
        self.assertEqual(february['earned'], EARNED_FEB)
        self.assertEqual(february['planned'], round(PLANNED_FEB, 2))
        self.assertEqual(february['actual'], 500.0)
        # Cumulative: it never goes down.
        for key in ('planned', 'earned', 'actual'):
            values = [point[key] for point in curve]
            self.assertEqual(values, sorted(values))
        self.assertEqual(curve[0]['earned'], 0.0)

    def test_the_last_point_is_the_status_date(self):
        curve = self._data(date_to='2026-02-10')['s_curve']
        self.assertEqual(curve[-1]['earned'], EARNED_JAN)
        self.assertEqual(curve[-1]['actual'], 500.0)

    def test_no_measurement_leaves_earned_and_the_indexes_empty(self):
        data = self._data(project_ids=[self.other_project.id])
        for key in ('earned_value', 'progress_pct', 'cpi', 'spi', 'eac',
                    'margin_to_date'):
            self.assertIsNone(data['kpis'][key], key)
        for point in data['s_curve']:
            self.assertIsNone(point['earned'])
            self.assertIsNone(point['planned'])

    def test_without_the_progress_module_the_block_is_empty(self):
        with patch.object(dashboard, 'PROGRESS_FIELDS',
                          frozenset(('no_such_field',))), \
                patch.object(dashboard, 'PROGRAMME_FIELDS',
                             frozenset(('no_such_field',))):
            data = self._data(date_to='2026-02-28')
        kpis = data['kpis']
        for key in ('earned_value', 'planned_value', 'progress_pct', 'cpi',
                    'spi', 'eac', 'margin_to_date'):
            self.assertIsNone(kpis[key], key)
        self.assertNotIn('earned_value', data['drill'])
        self.assertTrue(all(p['earned'] is None and p['planned'] is None
                            for p in data['s_curve']))
        # The rest of the dashboard still answers.
        self.assertEqual(kpis['boq_value'], TOTAL)

    def test_a_reader_sees_the_indexes_and_the_drill_down(self):
        data = self._data(self.reader, date_to='2026-02-28')
        # A reader reads no budget rate: the measurements are valued at the
        # selling rates, as progress; no cost index, no estimate at completion.
        self.assertEqual(data['kpis']['evm_basis'], 'selling')
        self.assertEqual(data['kpis']['earned_value'], 15000.0)
        self.assertEqual(data['kpis']['planned_value'], round(
            0.4 * TOTAL + 0.6 * TOTAL * 28 / 59, 2))
        self.assertIsNone(data['kpis']['bac'])
        self.assertIsNone(data['kpis']['cpi'])
        self.assertIsNone(data['kpis']['eac'])
        self.assertEqual(
            data['drill']['earned_value']['res_model'], 'construction.progress.line')

    def test_without_budget_rates_the_cost_figures_are_empty_not_a_division(self):
        # The items lose their budget rates: nothing to measure the cost of
        # the work against. Progress and the selling-rate indexes still answer.
        self.env.cr.execute(
            "UPDATE construction_boq_line SET cost_unit = 0, amount_cost = 0 "
            "WHERE project_id = %s", [self.project.id])
        self.env.invalidate_all()
        data = self._data(date_to='2026-02-28')
        kpis = data['kpis']
        self.assertEqual(kpis['evm_basis'], 'selling')
        self.assertEqual(kpis['earned_value'], 15000.0)
        for key in ('bac', 'cpi', 'eac'):
            self.assertIsNone(kpis[key], key)
        self.assertEqual(kpis['margin_to_date'], 14500.0)

    def _unbudget(self, item):
        self.env.cr.execute(
            "UPDATE construction_boq_line SET cost_unit = 0, amount_cost = 0 "
            "WHERE id = %s", [item.id])
        self.env.invalidate_all()

    def test_budget_coverage_is_the_share_of_the_bill_that_has_rates(self):
        kpis = self._data(date_to='2026-02-28')['kpis']
        self.assertEqual(kpis['budget_coverage_pct'], 100.0)
        self.assertEqual((kpis['budget_items'], kpis['items_total']), (2, 2))
        self.assertFalse(kpis['cost_withheld'])
        # 3.02 (15000 of 69000) loses its rate: 54000 / 69000 is covered.
        self._unbudget(self.a2)
        kpis = self._data(date_to='2026-02-28')['kpis']
        self.assertEqual(kpis['budget_coverage_pct'],
                         round(54000.0 * 100 / TOTAL, 1))
        self.assertEqual((kpis['budget_items'], kpis['items_total']), (1, 2))

    def test_cpi_and_eac_wait_for_enough_of_the_bill_to_be_budgeted(self):
        self._unbudget(self.a2)  # 78.3% covered, under the default 80
        kpis = self._data(date_to='2026-02-28')['kpis']
        self.assertTrue(kpis['cost_withheld'])
        self.assertEqual(kpis['evm_basis'], 'selling')
        for key in ('cpi', 'eac', 'bac'):
            self.assertIsNone(kpis[key], key)
        # SPI and the earned value stay, on the selling rates.
        self.assertEqual(kpis['earned_value'], 15000.0)
        planned = 0.4 * TOTAL + 0.6 * TOTAL * 28 / 59
        self.assertEqual(kpis['spi'], round(15000.0 / planned, 2))
        # A lower threshold shows them again.
        self.env['ir.config_parameter'].sudo().set_param(
            'construction_store.cpi_min_budget_coverage', '70')
        kpis = self._data(date_to='2026-02-28')['kpis']
        self.assertFalse(kpis['cost_withheld'])
        self.assertEqual(kpis['evm_basis'], 'cost')
        self.assertIsNotNone(kpis['cpi'])
        self.assertIsNotNone(kpis['eac'])
        # A threshold above the coverage hides them; a bad value means 80.
        self.env['ir.config_parameter'].sudo().set_param(
            'construction_store.cpi_min_budget_coverage', '90')
        self.assertIsNone(self._data(date_to='2026-02-28')['kpis']['cpi'])
        self.env['ir.config_parameter'].sudo().set_param(
            'construction_store.cpi_min_budget_coverage', 'abc')
        self.assertIsNone(self._data(date_to='2026-02-28')['kpis']['cpi'])

    def test_a_reader_gets_no_budget_coverage(self):
        kpis = self._data(self.reader, date_to='2026-02-28')['kpis']
        for key in ('budget_coverage_pct', 'budget_items', 'items_total',
                    'cpi_min_coverage'):
            self.assertIsNone(kpis[key], key)
        self.assertFalse(kpis['cost_withheld'])

    def test_a_zero_cost_gives_no_index_and_no_estimate(self):
        kpis = self._data(date_to='2025-12-31')['kpis']
        # Before the first measurement and before any cost.
        self.assertEqual(kpis['earned_value'], 0.0)
        self.assertIsNone(kpis['cpi'])
        self.assertIsNone(kpis['eac'])
        # Earned but nothing spent yet (January): no index, no estimate.
        kpis = self._data(date_to='2026-01-31')['kpis']
        self.assertEqual(kpis['earned_value'], EARNED_JAN)
        self.assertIsNone(kpis['cpi'])
        self.assertIsNone(kpis['eac'])

    def test_a_project_the_user_cannot_read_is_left_out(self):
        outsider = new_test_user(
            self.env, 'evm_outsider',
            'project.group_project_user,construction_project.group_project_reader',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        self.project.write({'privacy_visibility': 'followers'})
        self.env.flush_all()
        data = self._data(outsider, date_to='2026-02-28')
        self.assertNotIn(self.project.id, [p['id'] for p in data['projects']])
        self.assertNotIn(self.project.id, data['filters']['project_ids'])
        self.assertIsNone(data['kpis']['earned_value'])

    # --- labour: timesheet hours at the employee's hourly cost ----------------

    def _timesheets(self, hourly_cost=10.0):
        """January: 10 h. February: 8 h on the 5th, 2 h of overtime on the 6th.
        Each line carries its cost as its analytic amount, the hours at the
        hourly cost and overtime at 1.25, written here as Construction Attendance
        prices it so the figures do not hang on that module."""
        Line = self.env['account.analytic.line']
        if 'employee_id' not in Line._fields:
            self.skipTest("Timesheets are not installed.")
        employee = self.env['hr.employee'].create({
            'name': "Mason (evm test)", 'hourly_cost': hourly_cost,
            'company_id': self.company.id})
        lines = Line
        for day, hours, name, factor in (
                ('2026-01-20', 10.0, "[BIO] day", 1.0),
                ('2026-02-05', 8.0, "[BIO] day", 1.0),
                ('2026-02-06', 2.0, "[BIO] night - Overtime", 1.25)):
            line = Line.create({'name': name, 'project_id': self.project.id,
                                'employee_id': employee.id, 'unit_amount': hours,
                                'date': day})
            line.write({'amount': -hours * hourly_cost * factor})
            lines |= line
        self.env.flush_all()
        return lines

    def _hr_user(self):
        return new_test_user(
            self.env, 'evm_hr',
            'project.group_project_user,construction_project.group_project_manager,'
            'hr.group_hr_user,hr_timesheet.group_hr_timesheet_user',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])

    def test_labour_is_in_the_cpi_the_s_curve_and_the_monthly_chart(self):
        self._timesheets()
        data = self._data(self._hr_user(), date_to='2026-02-28')
        # January 10 h x 10; February 8 h x 10 + 2 h x 10 x 1.25.
        months = {m['month']: m for m in data['monthly']}
        self.assertEqual(months['2026-01']['labour'], 100.0)
        self.assertEqual(months['2026-02']['labour'], 105.0)
        self.assertEqual(months['2026-02']['materials'], 500.0)
        curve = {p['month']: p for p in data['s_curve']}
        self.assertEqual(curve['2026-01']['actual'], 100.0)
        self.assertEqual(curve['2026-02']['actual'], 705.0)
        # 15000 earned over 500 of material and 205 of labour.
        self.assertEqual(data['kpis']['cpi'], round(EARNED_FEB / 705.0, 2))
        self.assertEqual(data['kpis']['labour_state'], 'ok')
        # The Actual Cost card: the 500 of the cost report and the 205 the
        # timesheets of the job cost.
        self.assertEqual(data['kpis']['actual_labour'], 205.0)
        self.assertEqual(data['kpis']['actual_cost'], 705.0)
        # 705 of the 50500 budgeted.
        self.assertEqual(data['kpis']['actual_pct_of_budget'], 1.4)

    def test_labour_is_cut_at_the_end_date(self):
        self._timesheets()
        data = self._data(self._hr_user(), date_to='2026-02-05')
        # By the 5th: January's 100 and February's first 80, no overtime, no
        # sand (issued on the 10th); earned by then is January's 4500.
        self.assertEqual(data['kpis']['cpi'], round(EARNED_JAN / 180.0, 2))
        self.assertEqual(data['s_curve'][-1]['actual'], 180.0)

    def test_labour_is_what_the_timesheets_carry(self):
        # One cost of labour: the analytic amount on the lines, which Project
        # Profitability reads too. Priced at a factor of 2, the overtime line
        # costs 40, and February with it.
        overtime = self._timesheets().filtered(
            lambda line: line.name.endswith(" - Overtime"))
        overtime.write({'amount': -40.0})
        # The old overtime factor system parameter prices nothing here.
        self.env['ir.config_parameter'].set_param('construction.overtime_factor', '3')
        data = self._data(self._hr_user(), date_to='2026-02-28')
        months = {m['month']: m for m in data['monthly']}
        self.assertEqual(months['2026-02']['labour'], 80.0 + 40.0)
        self.assertEqual(data['kpis']['actual_labour'], 220.0)

    def test_a_zero_hourly_cost_adds_no_labour(self):
        self._timesheets(hourly_cost=0.0)
        data = self._data(self._hr_user(), date_to='2026-02-28')
        self.assertEqual(data['monthly'][-1]['labour'], 0.0)
        self.assertEqual(data['kpis']['cpi'], round(EARNED_FEB / 500.0, 2))

    def _user(self, login, groups):
        return new_test_user(
            self.env, login, groups + ',hr_timesheet.group_hr_timesheet_user',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])

    def test_a_project_manager_without_hr_rights_gets_the_labour(self):
        self._timesheets()
        manager = self._user(
            'evm_pm', 'project.group_project_user,construction_project.group_project_manager')
        self.assertFalse(manager.has_group('hr.group_hr_user'))
        data = self._data(manager, date_to='2026-02-28')
        self.assertEqual(data['kpis']['labour_state'], 'ok')
        self.assertEqual(data['kpis']['cpi'], round(EARNED_FEB / 705.0, 2))
        months = {m['month']: m for m in data['monthly']}
        self.assertEqual(months['2026-02']['labour'], 105.0)

    def test_without_the_right_to_read_hourly_costs_there_is_no_labour(self):
        self._timesheets()
        # A site engineer and a reader, even with timesheets, are not HR users
        # nor project managers: no money of labour, and no CPI either, since
        # it would read too good without it.
        engineer = self._user(
            'evm_eng', 'project.group_project_user,construction_project.group_project_engineer')
        reader = self._user(
            'evm_rd', 'project.group_project_user,construction_project.group_project_reader')
        for user in (engineer, reader):
            data = self._data(user, date_to='2026-02-28')
            self.assertEqual(data['kpis']['labour_state'], 'denied')
            self.assertIsNone(data['kpis']['cpi'])
            self.assertTrue(all(m['labour'] is None for m in data['monthly']))
            # the other costs are still there
            self.assertEqual(data['s_curve'][-1]['actual'], 500.0)
            self.assertIsNone(data['kpis']['actual_labour'])
            if user == engineer:
                self.assertEqual(data['kpis']['actual_cost'], 500.0)

    def test_without_timesheets_the_cost_is_the_material_one(self):
        with patch.object(type(self.env['construction.project.dashboard']),
                          '_construction_labour_state', lambda self: 'absent'):
            data = self._data(date_to='2026-02-28')
        self.assertEqual(data['kpis']['labour_state'], 'absent')
        self.assertEqual(data['kpis']['cpi'], round(EARNED_FEB / 500.0, 2))
        self.assertTrue(all(m['labour'] is None for m in data['monthly']))

    def test_without_the_reader_group_it_is_refused(self):
        clerk = new_test_user(
            self.env, 'evm_clerk', 'base.group_user',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        with self.assertRaises(AccessError):
            self._data(clerk)
