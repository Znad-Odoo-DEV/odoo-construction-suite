# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import ConstructionInvoiceCommon


@tagged('post_install', '-at_install')
class TestClientBilling(ConstructionInvoiceCommon):
    """The advance invoice, its recovery capped by what was invoiced, credit
    notes that clear a certificate, and the release of the retention."""

    def _taxes(self):
        income = self.journal.default_account_id
        taxes = (income.tax_ids.filtered(lambda t: t.type_tax_use == 'sale')
                 or self.company.account_sale_tax_id)
        self.assertTrue(taxes)
        self.assertEqual(set(taxes.mapped('amount_type')), {'percent'})
        return taxes

    def _rate(self):
        return sum(self._taxes().mapped('amount')) / 100.0

    def _entry(self, move, account):
        """The balance the posted entry puts on an account."""
        return sum(move.line_ids.filtered(
            lambda line: line.account_id == account).mapped('balance'))

    def _release(self, amount=None, user=None):
        user = user or self.accountant
        action = self.project.with_user(user).action_open_construction_retention_release()
        wizard = self.env[action['res_model']].with_user(user).with_context(
            action['context']).create({})
        if amount is not None:
            wizard.amount = amount
        return wizard

    # --- the advance --------------------------------------------------------

    def test_the_advance_is_invoiced_with_vat(self):
        self.assertAlmostEqual(self.project.construction_advance_amount, 200.0)
        self.assertAlmostEqual(self._figures()['advance_to_invoice'], 200.0)
        move = self._advance_invoice(post=False)
        self.assertRecordValues(move, [{
            'move_type': 'out_invoice',
            'state': 'draft',
            'partner_id': self.employer.id,
            'journal_id': self.journal.id,
            'company_id': self.company.id,
            'construction_project_id': self.project.id,
            'construction_invoice_kind': 'advance',
        }])
        self.assertRecordValues(move.invoice_line_ids, [{
            'price_unit': 200.0, 'account_id': self.advance_account.id,
            'tax_ids': self._taxes().ids, 'analytic_distribution': False,
        }])
        self.assertAlmostEqual(move.amount_tax, 200.0 * self._rate(), places=2)
        # a draft already covers it: no second invoice, nothing to recover yet
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_to_invoice'], 0.0)
        self.assertAlmostEqual(figures['advance_invoiced'], 0.0)
        with self.assertRaises(UserError):
            self._advance_invoice()
        move.with_user(self.accountant).action_post()
        # Dr the customer 200 + VAT, Cr customer advances 200, Cr output VAT
        receivable = move.line_ids.filtered(
            lambda line: line.account_id.account_type == 'asset_receivable')
        self.assertAlmostEqual(receivable.balance, 200.0 * (1 + self._rate()), places=2)
        self.assertAlmostEqual(self._entry(move, self.advance_account), -200.0)
        self.assertAlmostEqual(
            sum(move.line_ids.filtered('tax_line_id').mapped('balance')),
            -200.0 * self._rate(), places=2)
        self.assertFalse(move.line_ids.filtered('analytic_distribution'))
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_invoiced'], 200.0)
        self.assertAlmostEqual(figures['advance_to_recover'], 200.0)
        # the project lists its client documents
        project = self.project.with_user(self.accountant)
        self.assertEqual(project.construction_client_invoice_count, 1)
        self.assertEqual(project.action_open_construction_client_invoices()['res_id'], move.id)

    def test_the_advance_is_refused_without_what_it_needs(self):
        # nobody but an invoicing user who can read the job raises it
        billing_only = self._user('prog_billing_adv', 'account.group_account_invoice')
        for user in (self.manager, self.engineer, self.reader, billing_only):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self.project.with_user(user).action_create_construction_advance_invoice()
        # no customer advances account
        self.company.construction_advance_account_id = False
        with self.assertRaises(UserError):
            self._advance_invoice()
        self.company.construction_advance_account_id = self.advance_account
        # no advance on the contract
        self.project.sudo().construction_advance_percent = 0.0
        self.assertAlmostEqual(self.project.construction_advance_amount, 0.0)
        with self.assertRaises(UserError):
            self._advance_invoice()
        self.assertFalse(self.env['account.move'].search(
            [('construction_project_id', '=', self.project.id)]))
        # the amount can be typed as the contract states it
        self.project.sudo().construction_advance_amount = 150.0
        move = self._advance_invoice(post=False)
        self.assertAlmostEqual(move.amount_untaxed, 150.0)
        with self.assertRaises(ValidationError):
            self.project.sudo().construction_advance_amount = -1.0
        with self.assertRaises(ValidationError):
            self.project.sudo().construction_advance_percent = 101.0

    def test_a_partly_invoiced_advance_invoices_the_rest(self):
        self._advance_invoice()
        self.project.sudo().construction_advance_amount = 260.0
        move = self._advance_invoice()
        self.assertAlmostEqual(move.amount_untaxed, 60.0)
        self.assertAlmostEqual(self._figures()['advance_invoiced'], 260.0)

    # --- its recovery -------------------------------------------------------

    def test_nothing_is_recovered_of_an_advance_never_invoiced(self):
        move = self._invoice(self._period(1))
        self.assertFalse(self._line_on(move, self.advance_account))
        self.assertAlmostEqual(move.amount_untaxed, 360.0)
        # nor of one still in draft: only a posted advance invoice counts
        self._advance_invoice(post=False)
        move = self._invoice(self._period(2))
        self.assertFalse(self._line_on(move, self.advance_account))

    def test_the_recovery_is_capped_by_the_advance_left(self):
        self.project.sudo().construction_advance_amount = 30.0
        self._advance_invoice()
        # January takes its full 5 % of 400, and is left in draft
        january = self._invoice(self._period(1))
        recovery = self._line_on(january, self.advance_account)
        self.assertAlmostEqual(recovery.price_unit, -20.0)
        self.assertNotIn("capped", recovery.name)
        # February would take 20 too, but only 10 is left: the draft counts
        february = self._invoice(self._period(2))
        recovery = self._line_on(february, self.advance_account)
        self.assertAlmostEqual(recovery.price_unit, -10.0)
        self.assertIn("capped", recovery.name)
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_recovered'], 30.0)
        self.assertAlmostEqual(figures['advance_to_recover'], 0.0)
        # March has nothing left to take back: no line at all
        march = self._invoice(self._period(3, [
            (self.paint, 10.0, self.zone_a), (self.tiles, 5.0, None)]))
        self.assertFalse(self._line_on(march, self.advance_account))
        self.assertEqual(len(march.invoice_line_ids), 2)
        # a cancelled draft gives its share back
        february.button_cancel()
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_recovered'], 20.0)
        self.assertAlmostEqual(figures['advance_to_recover'], 10.0)

    # --- credit notes ---------------------------------------------------------

    def test_a_credit_note_clears_the_certificate(self):
        self._advance_invoice()
        period = self._period(1)
        first = self._invoice(period)
        first.with_user(self.accountant).action_post()
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_recovered'], 20.0)
        self.assertAlmostEqual(figures['retention_held'], 40.0)
        with self.assertRaises(UserError):
            period.with_user(self.manager).action_reset_to_draft()
        with self.assertRaises(UserError):
            self._invoice(period)
        # the tax invoice the client has is corrected with a credit note
        refund = self._credit_note(first)
        self.assertRecordValues(refund, [{
            'move_type': 'out_refund', 'state': 'posted',
            'reversed_entry_id': first.id,
            'construction_project_id': self.project.id, 'construction_invoice_kind': 'ipc',
        }])
        self.assertEqual(first.payment_state, 'reversed')
        billed = period.with_user(self.accountant)
        billed.invalidate_recordset()
        self.assertFalse(billed.is_invoiced)
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_recovered'], 0.0)
        self.assertAlmostEqual(figures['retention_held'], 0.0)
        # so the measurement can be reopened, corrected and invoiced again
        period.with_user(self.manager).action_reset_to_draft()
        self.assertEqual(period.state, 'draft')
        period.with_user(self.engineer).action_submit()
        period.with_user(self.manager).action_approve()
        second = self._invoice(period)
        self.assertAlmostEqual(
            self._line_on(second, self.advance_account).price_unit, -20.0)
        second.with_user(self.accountant).action_post()
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_recovered'], 20.0)
        self.assertAlmostEqual(figures['retention_held'], 40.0)
        # the credit note cannot be undone beside the invoice that replaced it
        with self.assertRaises(ValidationError):
            refund.with_user(self.accountant).button_draft()

    def test_a_partial_credit_note_leaves_the_certificate_live(self):
        period = self._period(1)
        move = self._invoice(period)
        move.with_user(self.accountant).action_post()
        wizard = self.env['account.move.reversal'].with_user(self.accountant).with_context(
            active_model='account.move', active_ids=move.ids,
        ).create({'journal_id': move.journal_id.id, 'reason': "Half"})
        refund = self.env['account.move'].browse(wizard.refund_moves()['res_id'])
        refund.write({'invoice_line_ids': [
            Command.update(line.id, {'price_unit': line.price_unit / 2})
            for line in refund.invoice_line_ids]})
        refund.with_user(self.accountant).action_post()
        self.assertEqual(move.payment_state, 'partial')
        self.assertEqual(move._construction_live(), move)
        with self.assertRaises(UserError):
            period.with_user(self.manager).action_reset_to_draft()
        # the job's figures net out the half it credits
        self.assertAlmostEqual(self._figures()['retention_held'], 20.0)

    def test_a_paid_advance_credited_in_full_is_invoiced_again(self):
        advance = self._advance_invoice()
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=advance.ids,
        ).create({'payment_date': advance.invoice_date})._create_payments()
        self.assertIn(advance.payment_state, ('paid', 'in_payment'))
        self._credit_note(advance)
        # paid first, yet a posted credit note cancels it out in full
        self.assertFalse(advance._construction_live())
        figures = self._figures()
        self.assertAlmostEqual(figures['advance_invoiced'], 0.0)
        self.assertAlmostEqual(figures['advance_to_invoice'], 200.0)
        again = self._advance_invoice()
        self.assertAlmostEqual(again.amount_untaxed, 200.0)
        # and nothing is recovered of the credited one
        move = self._invoice(self._period(1))
        self.assertAlmostEqual(
            self._line_on(move, self.advance_account).price_unit, -20.0)

    # --- the retention --------------------------------------------------------

    def test_the_retention_is_released_with_vat(self):
        for month in (1, 2):
            self._invoice(self._period(month)).with_user(self.accountant).action_post()
        # a draft certificate holds nothing yet
        self._invoice(self._period(3, [(self.paint, 10.0, self.zone_a)]))
        figures = self._figures()
        self.assertAlmostEqual(figures['retention_held'], 80.0)
        self.assertAlmostEqual(figures['retention_to_release'], 80.0)
        wizard = self._release()
        self.assertAlmostEqual(wizard.retention_held, 80.0)
        self.assertAlmostEqual(wizard.amount, 80.0)
        # never more than is held, never nothing
        for amount in (80.01, 0.0, -5.0):
            with self.subTest(amount=amount), self.assertRaises(UserError):
                self._release(amount).action_create_invoice()
        action = self._release(50.0).action_create_invoice()
        move = self.env['account.move'].browse(action['res_id'])
        self.assertRecordValues(move, [{
            'move_type': 'out_invoice', 'state': 'draft',
            'partner_id': self.employer.id,
            'construction_project_id': self.project.id, 'construction_invoice_kind': 'retention',
        }])
        self.assertRecordValues(move.invoice_line_ids, [{
            'price_unit': 50.0, 'account_id': self.retention_account.id,
            'tax_ids': self._taxes().ids, 'analytic_distribution': False,
        }])
        self.assertAlmostEqual(move.amount_tax, 50.0 * self._rate(), places=2)
        # a draft release already draws on what is held
        figures = self._figures()
        self.assertAlmostEqual(figures['retention_released'], 50.0)
        self.assertAlmostEqual(figures['retention_to_release'], 30.0)
        self.assertAlmostEqual(self._release().amount, 30.0)
        with self.assertRaises(UserError):
            self._release(31.0).action_create_invoice()
        # Dr the customer 50 + VAT, Cr retention receivable 50, Cr output VAT
        move.with_user(self.accountant).action_post()
        self.assertAlmostEqual(self._entry(move, self.retention_account), -50.0)
        receivable = move.line_ids.filtered(
            lambda line: line.account_id.account_type == 'asset_receivable')
        self.assertAlmostEqual(receivable.balance, 50.0 * (1 + self._rate()), places=2)

    def test_a_credited_certificate_holds_no_retention(self):
        january = self._invoice(self._period(1))
        january.with_user(self.accountant).action_post()
        self._invoice(self._period(2)).with_user(self.accountant).action_post()
        self._credit_note(january)
        self.assertAlmostEqual(self._figures()['retention_held'], 40.0)
        with self.assertRaises(UserError):
            self._release(40.01).action_create_invoice()
        self.assertTrue(self._release(40.0).action_create_invoice())

    def test_the_retention_release_is_refused_without_what_it_needs(self):
        # nothing held yet: nothing to release
        wizard = self._release()
        self.assertAlmostEqual(wizard.amount, 0.0)
        with self.assertRaises(UserError):
            wizard.action_create_invoice()
        self._invoice(self._period(1)).with_user(self.accountant).action_post()
        # nobody but an invoicing user who can read the job releases it
        billing_only = self._user('prog_billing_ret', 'account.group_account_invoice')
        for user in (self.manager, self.engineer, self.reader, billing_only):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self.project.with_user(user).action_open_construction_retention_release()
        with self.assertRaises(AccessError):
            self.env['construction.retention.release'].with_user(self.manager).create(
                {'project_id': self.project.id})
        with self.assertRaises(AccessError):
            self.project.with_user(self.manager)._construction_create_retention_release(10.0)
        # no retention receivable account
        wizard = self._release(10.0)
        self.company.construction_retention_account_id = False
        with self.assertRaises(UserError):
            wizard.action_create_invoice()
        self.assertFalse(self.env['account.move'].search([
            ('construction_project_id', '=', self.project.id),
            ('construction_invoice_kind', '=', 'retention')]))

    # --- who sees it, and each company its own --------------------------------

    def test_the_project_form_for_each_user(self):
        def arch(user):
            return self.env['project.project'].with_user(user).get_views(
                [(False, 'form')])['views']['form']['arch']
        accountant = arch(self.accountant)
        for name in ('action_create_construction_advance_invoice',
                     'action_open_construction_retention_release',
                     'construction_retention_held', 'construction_advance_to_recover',
                     'construction_client_invoice_count'):
            self.assertIn(name, accountant)
        manager = arch(self.manager)
        self.assertIn('construction_advance_amount', manager)
        for name in ('action_create_construction_advance_invoice', 'construction_retention_held',
                     'construction_client_invoice_count'):
            self.assertNotIn(name, manager)
        # and the form loads for the accountant, figures and all
        self.assertAlmostEqual(self._figures()['advance_invoiced'], 0.0)
        self.assertTrue(self.project.with_user(self.accountant).web_read({
            'construction_advance_to_invoice': {}, 'construction_retention_to_release': {},
            'construction_client_invoice_count': {}}))

    def test_each_company_bills_its_own_advance(self):
        other = self.setup_other_company(name="Northwind Builders")
        company_b = other['company']
        retention_b, advance_b = self._ipc_accounts(company_b)
        company_b.write({'construction_retention_account_id': retention_b.id,
                         'construction_advance_account_id': advance_b.id})
        manager_b = self._user('prog_manager_b3', 'construction_project.group_project_manager',
                               company=company_b)
        accountant_b = self._user('prog_accountant_b3', 'construction_project.group_project_reader',
                                  'account.group_account_invoice', company=company_b)
        project_b, _boq_b = self._make_job(company_b, "Harbour Depot", manager_b)
        project_b.sudo().write({'construction_client_id': self.employer.id,
                                'construction_advance_amount': 500.0})
        # this company's accountant cannot bill the other company's job
        with self.assertRaises(AccessError):
            project_b.with_user(self.accountant).action_create_construction_advance_invoice()
        with self.assertRaises(AccessError):
            project_b.with_user(self.accountant).action_open_construction_retention_release()
        # nor read its figures through the release window
        with self.assertRaises(AccessError):
            self.env['construction.retention.release'].with_user(self.accountant).create(
                {'project_id': project_b.id}).retention_held
        action = project_b.with_user(accountant_b).action_create_construction_advance_invoice()
        move = self.env['account.move'].browse(action['res_id'])
        self.assertRecordValues(move, [{
            'company_id': company_b.id,
            'journal_id': other['default_journal_sale'].id,
            'construction_project_id': project_b.id,
        }])
        self.assertEqual(move.invoice_line_ids.account_id, advance_b)
        self.assertEqual(move.invoice_line_ids.tax_ids, other['default_tax_sale'])
        move.with_user(accountant_b).action_post()
        # each job reads its own company's documents
        project_b = project_b.with_user(accountant_b)
        self.assertAlmostEqual(project_b.construction_advance_invoiced, 500.0)
        self.assertAlmostEqual(project_b.construction_advance_to_invoice, 0.0)
        self.assertAlmostEqual(
            self.project._construction_client_billing_figures()[self.project.id]
            ['advance_invoiced'], 0.0)
