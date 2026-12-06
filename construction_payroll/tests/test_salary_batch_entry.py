# -*- coding: utf-8 -*-
"""The salary batch's entry charges the employees' own analytic accounts and
no project: a project's labour is what its timesheets cost.
construction_strip_project_analytic takes the projects off the entries made before.

Two payslips of a 2031 batch (a month no real batch is in): the mason's
3000 of salary (2000 basic, 600 housing, 300 travel, 100 other) and 60 of
overtime, worked on two sites and charged to his own account; the helper's
2000 basic, on one site, with no analytic account of his own. The entry
is 5060 each side.
"""
from datetime import date

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

MONTH_END = date(2031, 1, 31)


@tagged('post_install', '-at_install', 'construction_salary_batch_entry')
class TestSalaryBatchEntry(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        company = cls.company = env.company
        Account = env['account.account']
        cls.salaries = Account.create({
            'code': '619951', 'name': "Salaries (entry test)",
            'account_type': 'expense'})
        payable = Account.create({
            'code': '219951', 'name': "Salaries Payable (entry test)",
            'account_type': 'liability_current'})
        company.construction_salary_journal_id = env['account.journal'].create({
            'name': "Salaries (entry test)", 'code': 'TSJE',
            'type': 'general', 'company_id': company.id})
        # Every leg on accounts of the test, whatever the database has set.
        Type = env['construction.expense.type']
        for code in ('basic', 'housing', 'transport', 'other', 'overtime',
                     'salary_payable'):
            account = payable if code == 'salary_payable' else cls.salaries
            etype = Type._for_code(code) or Type.create({'name': code, 'code': code})
            line = etype._line_for(company)
            if line:
                line.account_id = account
            else:
                env['construction.expense.type.account'].create({
                    'expense_type_id': etype.id, 'company_id': company.id,
                    'account_id': account.id})

        Analytic = env['account.analytic.account']
        project_plan, _other_plans = env['account.analytic.plan']._get_all_plans()
        cls.staff_plan = env['account.analytic.plan'].create(
            {'name': "Salaries & Wages (entry test)"})
        cls.site_a, cls.site_b = env['project.project'].create([
            {'name': "Entry Test Site A", 'company_id': company.id},
            {'name': "Entry Test Site B", 'company_id': company.id}])
        for site in (cls.site_a, cls.site_b):
            if not site.account_id:
                site.account_id = Analytic.create(
                    {'name': site.name, 'plan_id': project_plan.id})
        cls.sites = (cls.site_a | cls.site_b).account_id

        Employee = env['hr.employee']
        cls.mason = Employee.create({'name': "Entry Test Mason", 'company_id': company.id})
        cls.helper = Employee.create({'name': "Entry Test Helper", 'company_id': company.id})
        # After the create: a rule of the database may give a new employee an
        # account of its own.
        cls.mason_account = Analytic.create({
            'name': "Entry Test Mason", 'plan_id': cls.staff_plan.id,
            'company_id': company.id})
        cls.mason.construction_analytic_account_id = cls.mason_account
        cls.helper.construction_analytic_account_id = False

        cls.batch = env['construction.salary.batch'].create({
            'name': "2031JAN/TEST/Entry", 'company_id': company.id,
            'period_date': date(2031, 1, 1), 'show_project_distribution': True})
        Slip = env['construction.payslip']
        mason_slip = Slip.create({
            'employee_id': cls.mason.id, 'batch_id': cls.batch.id,
            'days': 30, 'total_attendance': 30.0,
            'basic_salary': 2000.0, 'house_allowance': 600.0,
            'transport_allowance': 300.0, 'other_allowance': 100.0,
            'overtime_reg': 4.0, 'ot_rate_regular': 15.0})
        helper_slip = Slip.create({
            'employee_id': cls.helper.id, 'batch_id': cls.batch.id,
            'days': 30, 'total_attendance': 30.0, 'basic_salary': 2000.0})
        # Where the time went: what the entry used to split the money by.
        env['construction.payslip.project'].create([
            {'payslip_id': mason_slip.id, 'project_id': cls.site_a.id,
             'total_attendance': 20.0, 'allocated_attendance': 20.0,
             'total_overtime_reg': 4.0},
            {'payslip_id': mason_slip.id, 'project_id': cls.site_b.id,
             'total_attendance': 10.0, 'allocated_attendance': 10.0},
            {'payslip_id': helper_slip.id, 'project_id': cls.site_a.id,
             'total_attendance': 30.0, 'allocated_attendance': 30.0}])
        cls.batch.state = 'approved'

    def _entry(self):
        self.batch.action_create_journal_entry()
        move = self.batch.move_id
        self.assertTrue(move)
        return move

    def _analytic(self, move, accounts, column='account_id'):
        """What the posted entry's analytic lines put on the accounts."""
        lines = self.env['account.analytic.line'].search([
            ('move_line_id', 'in', move.line_ids.ids), (column, 'in', accounts.ids)])
        return -sum(lines.mapped('amount'))

    @staticmethod
    def _leg(move, debit):
        return move.line_ids.filtered(lambda line: line.debit == debit)

    def test_the_entry_charges_the_employee_and_no_project(self):
        move = self._entry()
        named = {int(account_id) for line in move.line_ids
                 for key in line.analytic_distribution or {}
                 for account_id in key.split(',')}
        self.assertFalse(named & set(self.sites.ids), "no project on the salary entry")
        self.assertEqual(named, {self.mason_account.id})
        # The mason's legs are his alone; half the basic is the helper's, who
        # has no account: that half carries none.
        self.assertEqual(self._leg(move, 600.0).analytic_distribution,
                         {str(self.mason_account.id): 100.0})
        self.assertEqual(self._leg(move, 60.0).analytic_distribution,
                         {str(self.mason_account.id): 100.0})
        self.assertEqual(self._leg(move, 4000.0).analytic_distribution,
                         {str(self.mason_account.id): 50.0})
        # The totals do not move: the payslips' gross and overtime, and their
        # net on the payable.
        self.assertEqual(sum(move.line_ids.mapped('debit')), 5060.0)
        self.assertEqual(sum(move.line_ids.mapped('credit')), 5060.0)
        self.assertEqual(sum(self.batch.payslip_ids.mapped('net_amount')), 5060.0)
        move.action_post()
        self.assertEqual(self._analytic(move, self.sites), 0.0)
        self.assertEqual(self._analytic(move, self.mason_account,
                                        self.staff_plan._column_name()), 3060.0)

    def test_strip_project_analytic(self):
        move = self._entry()
        # The entry as Construction Payroll 1.118 made it: the mason's housing split
        # over the two sites with him, the basic charged half to site A with
        # him and half (the helper's) to site A alone.
        a, b = str(self.site_a.account_id.id), str(self.site_b.account_id.id)
        me = str(self.mason_account.id)
        housing, basic = self._leg(move, 600.0), self._leg(move, 4000.0)
        housing.analytic_distribution = {f"{a},{me}": 60.0, f"{b},{me}": 40.0}
        basic.analytic_distribution = {f"{a},{me}": 50.0, a: 50.0}
        move.action_post()
        mason_column = self.staff_plan._column_name()
        self.assertEqual(self._analytic(move, self.sites), 4600.0)
        self.assertEqual(self._analytic(move, self.mason_account, mason_column), 3060.0)

        Batch = self.env['construction.salary.batch']
        report = Batch.construction_strip_project_analytic(MONTH_END, MONTH_END)
        self.assertTrue(report['dry_run'])
        self.assertEqual(report['batches'], 1)
        self.assertEqual(report['entries_to_change'], 1)
        self.assertEqual(report['lines_to_change'], 2)
        self.assertEqual(report['written'], 0)
        self.assertEqual(report['projects'][self.site_a.account_id.display_name], 4360.0)
        self.assertEqual(report['projects'][self.site_b.account_id.display_name], 240.0)
        self.assertEqual(report['total_removed'], 4600.0)
        # A dry run writes nothing.
        self.assertEqual(housing.analytic_distribution,
                         {f"{a},{me}": 60.0, f"{b},{me}": 40.0})
        self.assertEqual(self._analytic(move, self.sites), 4600.0)

        report = Batch.construction_strip_project_analytic(MONTH_END, MONTH_END, dry_run=False)
        self.assertEqual(report['written'], 2)
        self.assertEqual(housing.analytic_distribution, {me: 100.0})
        self.assertEqual(basic.analytic_distribution, {me: 50.0})
        # The analytic lines are rebuilt: nothing on the sites, the mason's
        # money where it was, the entry itself untouched.
        self.assertEqual(self._analytic(move, self.sites), 0.0)
        self.assertEqual(self._analytic(move, self.mason_account, mason_column), 3060.0)
        self.assertEqual(move.state, 'posted')
        self.assertEqual(sum(move.line_ids.mapped('debit')), 5060.0)
        self.assertEqual(housing.account_id, self.salaries)
        # Run again: nothing left to take off.
        report = Batch.construction_strip_project_analytic(MONTH_END, MONTH_END, dry_run=False)
        self.assertEqual(report['lines_to_change'], 0)
        self.assertEqual(report['total_removed'], 0.0)

    def test_a_draft_entry_is_left_unless_asked(self):
        move = self._entry()
        a, me = str(self.site_a.account_id.id), str(self.mason_account.id)
        housing = self._leg(move, 600.0)
        housing.analytic_distribution = {f"{a},{me}": 100.0}
        Batch = self.env['construction.salary.batch']
        self.assertEqual(
            Batch.construction_strip_project_analytic(MONTH_END, MONTH_END)['batches'], 0)
        report = Batch.construction_strip_project_analytic(
            MONTH_END, MONTH_END, dry_run=False, include_draft=True)
        self.assertEqual(report['written'], 1)
        self.assertEqual(housing.analytic_distribution, {me: 100.0})
        self.assertEqual(move.state, 'draft')

    def test_only_an_administrator_strips(self):
        clerk = new_test_user(self.env, 'entry_test_clerk', 'base.group_user')
        with self.assertRaises(AccessError):
            self.env['construction.salary.batch'].with_user(clerk).construction_strip_project_analytic(
                MONTH_END, MONTH_END, dry_run=False)
