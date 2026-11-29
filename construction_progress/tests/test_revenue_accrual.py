# -*- coding: utf-8 -*-
from datetime import date, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import SscInvoiceCommon


@tagged('post_install', '-at_install')
class TestRevenueAccrual(SscInvoiceCommon):
    """The month-end revenue accrual of the job: 400 of work approved in
    January, against what its certificates billed and posted."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.asset_account, cls.liability_account = cls._accrual_accounts(cls.company)
        cls.misc_journal = cls.company_data['default_journal_misc']
        cls.company.write({
            'construction_contract_asset_account_id': cls.asset_account.id,
            'construction_contract_liability_account_id': cls.liability_account.id,
            'construction_accrual_journal_id': cls.misc_journal.id,
        })
        cls.revenue = cls.journal.default_account_id
        # the accountant: full accounting features, no progress applications
        cls.bookkeeper = cls._user('prog_bookkeeper', 'account.group_account_user')

    @classmethod
    def _accrual_accounts(cls, company):
        Account = cls.env['account.account'].with_company(company)
        return (
            Account.create({'name': "Contract assets", 'code': '132800',
                            'account_type': 'asset_current'}),
            Account.create({'name': "Contract liabilities", 'code': '212800',
                            'account_type': 'liability_current'}),
        )

    def _wizard(self, day=None, projects=None, user=None):
        return self.env['construction.revenue.accrual'].with_user(user or self.bookkeeper).create({
            'date': day or self._d(1, 31),
            'project_ids': [Command.set((projects or self.project).ids)],
        })

    def _accrue(self, day=None, projects=None, user=None):
        """Create Draft Entries, as the accountant: (accrual, reversal)."""
        action = self._wizard(day, projects, user).action_create_entries()
        moves = self.env['account.move'].search(action['domain'])
        accrual = moves.filtered(lambda move: move.construction_accrual_role == 'accrual')
        return accrual, moves - accrual

    def _lines(self, move):
        return [(line.account_id, line.balance, line.analytic_distribution or False)
                for line in move.line_ids.sorted(lambda line: (line.balance, line.id))]

    def _post_certificate(self, period, day, work=None):
        move = self._invoice(period).with_user(self.accountant)
        values = {'invoice_date': day}
        if work is not None:
            values['invoice_line_ids'] = [Command.update(
                self._line_on(move, self.revenue).id, {'price_unit': work})]
        move.write(values)
        move.with_user(self.accountant).action_post()
        return move

    # --- the two sides ------------------------------------------------------

    def test_work_done_not_billed_is_a_contract_asset(self):
        self._period()
        accrual, reversal = self._accrue()
        analytic = {str(self.analytic.id): 100.0}
        self.assertRecordValues(accrual, [{
            'state': 'draft', 'move_type': 'entry', 'date': self._d(1, 31),
            'journal_id': self.misc_journal.id, 'company_id': self.company.id,
            'construction_accrual_role': 'accrual', 'construction_accrual_date': self._d(1, 31),
        }])
        self.assertEqual(self._lines(accrual), [
            (self.revenue, -400.0, analytic),
            (self.asset_account, 400.0, False),
        ])
        self.assertEqual(accrual.line_ids.partner_id, self.employer)
        # the reversal: the first day of the next month, in draft too
        self.assertRecordValues(reversal, [{
            'state': 'draft', 'date': self._d(2, 1),
            'reversed_entry_id': accrual.id, 'construction_accrual_role': 'reversal',
            'construction_accrual_date': self._d(1, 31),
        }])
        self.assertEqual(self._lines(reversal), [
            (self.asset_account, -400.0, False),
            (self.revenue, 400.0, analytic),
        ])
        # nothing is posted by the run; the accountant posts both
        accrual.with_user(self.bookkeeper).action_post()
        reversal.with_user(self.bookkeeper).action_post()
        self.assertEqual((accrual | reversal).mapped('state'), ['posted', 'posted'])

    def test_work_billed_ahead_is_a_contract_liability(self):
        period = self._period()
        # the certificate bills 500 of work where 400 was measured
        self._post_certificate(period, self._d(1, 31), work=500.0)
        accrual, reversal = self._accrue()
        self.assertEqual(self._lines(accrual), [
            (self.liability_account, -100.0, False),
            (self.revenue, 100.0, {str(self.analytic.id): 100.0}),
        ])
        self.assertEqual(self._lines(reversal)[0][:2], (self.revenue, -100.0))

    def test_jobs_of_a_run_share_one_entry(self):
        lead = self.lead
        depot, boq = self._make_job(self.company, "Harbour Depot", lead)
        tiles = boq.line_ids.filtered(lambda line: line.code == '7.02')
        sheet = self._approved(self._d(1, 1), self._d(1, 31), [(tiles, 5.0, None)],
                               project=depot)
        depot.sudo().partner_id = self.customer
        self._post_certificate(sheet, self._d(1, 20), work=150.0)
        self._period()
        accrual, _reversal = self._accrue(projects=self.project | depot)
        self.assertEqual(len(accrual), 1)
        self.assertEqual(len(accrual.line_ids), 4)
        self.assertAlmostEqual(sum(accrual.line_ids.mapped('balance')), 0.0)
        by_account = {account: balance for account, balance, _a in self._lines(accrual)}
        self.assertEqual(by_account[self.asset_account], 400.0)
        self.assertEqual(by_account[self.liability_account], -50.0)

    def test_only_posted_certificates_to_the_date_are_billed(self):
        period = self._period()
        move = self._invoice(period)
        # a draft certificate bills nothing yet
        accrual, reversal = self._accrue()
        self.assertEqual(self._lines(accrual)[-1][:2], (self.asset_account, 400.0))
        (accrual | reversal).button_cancel()
        # posted after the month end, it is February's
        move.with_user(self.accountant).write({'invoice_date': self._d(2, 3)})
        move.with_user(self.accountant).action_post()
        accrual, reversal = self._accrue()
        self.assertEqual(self._lines(accrual)[-1][:2], (self.asset_account, 400.0))
        # at the end of February it is billed, and there is nothing to accrue
        with self.assertRaises(UserError):
            self._accrue(day=self._d(2, 28))
        # a posted credit note takes back what it reverses, from its own date
        refund = self._credit_note(move)
        accrual, _reversal = self._accrue(day=refund.date)
        self.assertEqual(self._lines(accrual)[-1][:2], (self.asset_account, 400.0))

    # --- what it refuses ----------------------------------------------------

    def test_the_accounts_and_the_journal_must_be_set(self):
        self._period()
        for field in ('construction_contract_asset_account_id', 'construction_contract_liability_account_id',
                      'construction_accrual_journal_id'):
            with self.subTest(field=field):
                value = self.company[field]
                self.company[field] = False
                with self.assertRaises(UserError):
                    self._accrue()
                self.company[field] = value
        self.assertFalse(self.env['account.move'].search(
            [('construction_accrual_role', '!=', False)]))

    def test_no_journal_is_guessed(self):
        """Without the journal of the settings the run is refused, never
        entered in the company's first miscellaneous journal (the tax
        adjustments one, on a real database)."""
        self._period()
        self.company.construction_accrual_journal_id = False
        wizard = Form(self.env['construction.revenue.accrual'].with_user(self.bookkeeper))
        self.assertFalse(wizard.journal_id)
        with self.assertRaisesRegex(UserError, 'Invoicing settings'):
            self._accrue()
        self.assertFalse(self.env['account.move'].search(
            [('construction_accrual_role', '!=', False)]))

    def test_the_settings(self):
        journal = self.misc_journal.copy({'name': "Accruals", 'code': 'ACCR'})
        settings = self.env['res.config.settings'].create({
            'construction_accrual_journal_id': journal.id,
        })
        settings.execute()
        self.assertEqual(self.company.construction_accrual_journal_id, journal)
        self._period()
        accrual, reversal = self._accrue()
        self.assertEqual((accrual | reversal).journal_id, journal)
        receivable = self.company_data['default_account_receivable']
        with self.assertRaises(ValidationError):
            self.company.construction_contract_asset_account_id = receivable
        with self.assertRaises(ValidationError):
            self.company.construction_contract_liability_account_id = self.asset_account
        with self.assertRaises(ValidationError):
            self.company.construction_accrual_journal_id = self.journal

    def test_one_live_accrual_per_month_end(self):
        self._period()
        accrual, reversal = self._accrue()
        with self.assertRaises(UserError):
            self._accrue()
        # another month end is another accrual
        later, _later_reversal = self._accrue(day=self._d(2, 28))
        self.assertNotEqual(later, accrual)
        (accrual | reversal).button_cancel()
        again, _again_reversal = self._accrue()
        self.assertNotEqual(again, accrual)
        # the cancelled one cannot come back beside its replacement
        with self.assertRaises(ValidationError):
            accrual.button_draft()

    def test_another_companys_jobs_stay_out(self):
        self._period()
        other = self.setup_other_company(name="Northwind Builders")
        company_b = other['company']
        manager_b = self._user('prog_manager_acc_b', 'construction_project.group_project_manager',
                               company=company_b)
        project_b, _boq_b = self._make_job(company_b, "Harbour Depot", manager_b)
        # even for a bookkeeper of both companies, a run is one company's
        self.bookkeeper.sudo().company_ids = [Command.link(company_b.id)]
        with self.assertRaises(UserError):
            self._wizard(projects=self.project | project_b)
        # a bookkeeper of the other company cannot run it on this one's jobs
        bookkeeper_b = self._user('prog_bookkeeper_b', 'account.group_account_user',
                                  company=company_b)
        # (an access error is a user error too: whichever stops it)
        with self.assertRaises(UserError):
            self._wizard(user=bookkeeper_b)
        # the jobs offered are the company's own with an approved measurement
        wizard = Form(self.env['construction.revenue.accrual'].with_user(self.bookkeeper))
        self.assertEqual(wizard.project_ids[:], self.project)

    def test_only_an_accountant_accrues(self):
        self._period()
        for user in (self.accountant, self.manager, self.engineer):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self._accrue(user=user)
        administrator = self._user('prog_acc_admin', 'account.group_account_manager')
        accrual, _reversal = self._accrue(user=administrator)
        self.assertEqual(accrual.state, 'draft')

    # --- the dates ------------------------------------------------------------

    def test_the_dates(self):
        today = fields.Date.context_today(self.env.user)
        wizard = Form(self.env['construction.revenue.accrual'].with_user(self.bookkeeper))
        self.assertEqual(wizard.date, today.replace(day=1) - timedelta(days=1))
        self.assertEqual(wizard.reversal_date, today.replace(day=1))
        wizard.date = date(2026, 2, 28)
        self.assertEqual(wizard.reversal_date, date(2026, 3, 1))
        wizard.date = date(2026, 12, 31)
        self.assertEqual(wizard.reversal_date, date(2027, 1, 1))
        self.assertEqual(wizard.journal_id, self.misc_journal)
        self._period()
        wizard.date = self._d(1, 31)
        wizard.project_ids.add(self.project)
        self.assertIn('Contract asset', wizard.summary_html)

    # --- the expected loss, shown and never posted ----------------------------

    def test_the_expected_loss_is_shown_not_posted(self):
        if 'construction.project.dashboard' not in self.env:
            self.skipTest("the Progress and Planning dashboard is not installed")
        self._period()
        moves = self.env['account.move'].search_count([])
        Dashboard = type(self.env['construction.project.dashboard'])

        def forecast(eac):
            return lambda self, project_ids=False, date_from=False, date_to=False: {
                'kpis': {'eac': eac}}

        with patch.object(Dashboard, 'get_dashboard_data', forecast(2500.0)):
            html = self._wizard().loss_html
        self.assertIn('IAS 37', html)
        self.assertIn('500.00', html)
        with patch.object(Dashboard, 'get_dashboard_data', forecast(1800.0)):
            html = self._wizard().loss_html
        self.assertNotIn('IAS 37', html)
        with patch.object(Dashboard, 'get_dashboard_data', forecast(None)):
            self.assertIn(self.project.name, self._wizard().loss_html)
        # the bookkeeper may not read the dashboard itself: it says so
        self.assertIn('cannot read', self._wizard().loss_html)
        self.assertEqual(self.env['account.move'].search_count([]), moves)
