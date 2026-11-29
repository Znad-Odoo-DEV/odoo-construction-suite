# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestProjectActualCost(TransactionCase):
    """The project's actual cost is every cost line of its analytic account,
    credits included, and none of its revenue."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plan, _other_plans = cls.env['account.analytic.plan']._get_all_plans()
        Analytic = cls.env['account.analytic.account']
        cls.analytic_a = Analytic.create({'name': "Tower A", 'plan_id': plan.id})
        cls.analytic_b = Analytic.create({'name': "Tower B", 'plan_id': plan.id})
        cls.project_a = cls.env['project.project'].create(
            {'name': "Tower A", 'account_id': cls.analytic_a.id})
        cls.project_b = cls.env['project.project'].create(
            {'name': "Tower B", 'account_id': cls.analytic_b.id})
        Account = cls.env['account.account']
        cls.expense = Account.create({
            'code': '410901', 'name': "Materials (test)",
            'account_type': 'expense_direct_cost'})
        cls.income = Account.create({
            'code': '310901', 'name': "Contract revenue (test)",
            'account_type': 'income'})
        cls.stock = Account.create({
            'code': '118901', 'name': "Site's inventory (test)",
            'account_type': 'asset_current'})
        cls.partner = cls.env['res.partner'].create({'name': "Cement Supplier"})

    def _move(self, move_type, account, amount, analytic):
        move = self.env['account.move'].create({
            'move_type': move_type,
            'partner_id': self.partner.id,
            'invoice_date': '2026-11-01',
            'invoice_line_ids': [Command.create({
                'name': "Cement", 'quantity': 1.0, 'price_unit': amount,
                'account_id': account.id, 'tax_ids': [Command.clear()],
                'analytic_distribution': {str(analytic.id): 100.0},
            })],
        })
        move.action_post()
        return move

    def _stock_line(self, analytic, amount):
        """What stock_account writes for a valued move on the project: an
        analytic line with no financial account."""
        return self.env['account.analytic.line'].create({
            'name': "WH/RET/0001", 'account_id': analytic.id,
            'amount': amount, 'category': 'other'})

    def _cost(self, project):
        project.invalidate_recordset(['construction_actual_cost', 'construction_cost_remaining'])
        return project.construction_actual_cost

    def test_bill_less_its_refund(self):
        self._move('in_invoice', self.expense, 10000.0, self.analytic_a)
        self.assertAlmostEqual(self._cost(self.project_a), 10000.0, 2)
        self._move('in_refund', self.expense, 1000.0, self.analytic_a)
        self.assertAlmostEqual(self._cost(self.project_a), 9000.0, 2)

    def test_return_from_site_takes_cost_off(self):
        self._stock_line(self.analytic_a, -2000.0)   # consumed on site
        self._stock_line(self.analytic_a, 500.0)     # returned to the store
        self.assertAlmostEqual(self._cost(self.project_a), 1500.0, 2)

    def test_transfer_is_counted_once(self):
        # 10,000 of cement bought for A and sent to B's store: A 0, B 10,000
        self._move('in_invoice', self.expense, 10000.0, self.analytic_a)
        self._stock_line(self.analytic_a, 10000.0)
        self._stock_line(self.analytic_b, -10000.0)
        self.assertAlmostEqual(self._cost(self.project_a), 0.0, 2)
        self.assertAlmostEqual(self._cost(self.project_b), 10000.0, 2)

    def test_revenue_and_balance_sheet_lines_are_no_cost(self):
        self._move('in_invoice', self.expense, 4000.0, self.analytic_a)
        # the client's invoice on the job, and its credit note
        self._move('out_invoice', self.income, 50000.0, self.analytic_a)
        self._move('out_refund', self.income, 5000.0, self.analytic_a)
        # a stocked purchase on the job's store under perpetual valuation:
        # an asset until it is issued, which has its own line
        self._move('in_invoice', self.stock, 3000.0, self.analytic_a)
        self.assertAlmostEqual(self._cost(self.project_a), 4000.0, 2)
        self.assertEqual(self.project_b.construction_actual_cost, 0.0)

    def test_budget_remaining(self):
        self._move('in_invoice', self.expense, 4000.0, self.analytic_a)
        self._move('in_refund', self.expense, 500.0, self.analytic_a)
        self.project_a.invalidate_recordset()
        self.assertAlmostEqual(
            self.project_a.construction_cost_remaining,
            (self.project_a.construction_boq_cost or 0.0) - 3500.0, 2)
