# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import ConstructionInvoiceCommon


@tagged('post_install', '-at_install')
class TestProgressInvoice(ConstructionInvoiceCommon):
    """The client invoice of an approved measurement: 400 of work, 10 %
    retention, 5 % advance recovery of a 200 advance invoiced and posted."""

    def test_invoice_of_an_approved_measurement(self):
        self._advance_invoice()
        period = self._period()
        move = self._invoice(period)
        self.assertRecordValues(move, [{
            'move_type': 'out_invoice',
            'state': 'draft',
            'partner_id': self.employer.id,
            'journal_id': self.journal.id,
            'company_id': self.company.id,
            'invoice_origin': period.name,
            'construction_progress_period_id': period.id,
            'construction_project_id': self.project.id,
            'construction_invoice_kind': 'ipc',
        }])
        # the taxes Odoo gives a sales line with no product: the income
        # account's, else the company's default sales tax
        income = self.journal.default_account_id
        taxes = (income.tax_ids.filtered(lambda t: t.type_tax_use == 'sale')
                 or self.company.account_sale_tax_id)
        self.assertTrue(taxes)
        lines = move.invoice_line_ids.sorted(lambda line: -line.price_unit)
        self.assertRecordValues(lines, [
            {'price_unit': 400.0, 'account_id': income.id, 'tax_ids': taxes.ids,
             'analytic_distribution': {str(self.analytic.id): 100.0}},
            {'price_unit': -20.0, 'account_id': self.advance_account.id,
             'tax_ids': taxes.ids, 'analytic_distribution': False},
            {'price_unit': -40.0, 'account_id': self.retention_account.id,
             'tax_ids': taxes.ids, 'analytic_distribution': False},
        ])
        # VAT on what the certificate bills: the work less what came off it
        self.assertAlmostEqual(move.amount_untaxed, 340.0)
        self.assertEqual(taxes.amount_type, 'percent')
        self.assertAlmostEqual(move.amount_tax, 340.0 * sum(taxes.mapped('amount')) / 100.0,
                               places=2)
        # the invoices are shown to the invoicing users only
        billed = period.with_user(self.accountant)
        self.assertEqual(billed.invoice_ids, move)
        self.assertEqual(billed.invoice_count, 1)
        self.assertTrue(billed.is_invoiced)
        with self.assertRaises(AccessError):
            period.with_user(self.engineer).invoice_ids
        action = billed.action_open_client_invoices()
        self.assertEqual(action['res_id'], move.id)

    def test_the_project_customer_when_there_is_no_employer(self):
        self.project.sudo().construction_client_id = False
        move = self._invoice(self._period())
        self.assertEqual(move.partner_id, self.customer)

    def test_nobody_to_invoice_is_refused(self):
        self.project.sudo().write({'construction_client_id': False, 'partner_id': False})
        with self.assertRaises(UserError):
            self._invoice(self._period())

    def test_only_an_approved_measurement_is_invoiced(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 20.0, self.zone_a)])
        with self.assertRaises(UserError):
            self._invoice(sheet)
        sheet.action_submit()
        with self.assertRaises(UserError):
            self._invoice(sheet)
        self.assertFalse(sheet.sudo().invoice_ids)

    def test_a_measurement_is_invoiced_once(self):
        period = self._period()
        first = self._invoice(period)
        with self.assertRaises(UserError):
            self._invoice(period)
        first.button_cancel()
        second = self._invoice(period)
        self.assertNotEqual(first, second)
        self.assertEqual(period.with_user(self.accountant).invoice_count, 2)
        self.assertTrue(period.with_user(self.accountant).is_invoiced)
        # the cancelled one cannot come back beside its replacement
        with self.assertRaises(ValidationError):
            first.button_draft()

    def test_an_invoiced_measurement_cannot_be_reopened(self):
        period = self._period()
        move = self._invoice(period)
        with self.assertRaises(UserError):
            period.with_user(self.manager).action_reset_to_draft()
        move.button_cancel()
        period.with_user(self.manager).action_reset_to_draft()
        self.assertEqual(period.state, 'draft')

    def test_accounts_must_be_set(self):
        period = self._period()
        self.company.construction_retention_account_id = False
        with self.assertRaises(UserError):
            self._invoice(period)
        self.company.construction_retention_account_id = self.retention_account
        self.company.construction_advance_account_id = False
        with self.assertRaises(UserError):
            self._invoice(period)
        self.assertFalse(period.sudo().invoice_ids)
        # a job with no advance to recover needs no advance account
        self.project.sudo().construction_advance_recovery_percent = 0.0
        move = self._invoice(period)
        self.assertEqual(len(move.invoice_line_ids), 2)
        self.assertAlmostEqual(move.amount_untaxed, 360.0)

    def test_the_settings_journal_is_used(self):
        journal = self.journal.copy({'name': "Client Certificates", 'code': 'IPC'})
        settings = self.env['res.config.settings'].create({
            'construction_ipc_journal_id': journal.id,
        })
        settings.execute()
        self.assertEqual(self.company.construction_ipc_journal_id, journal)
        move = self._invoice(self._period())
        self.assertEqual(move.journal_id, journal)

    def test_accounts_must_be_of_the_right_kind(self):
        receivable = self.company_data['default_account_receivable']
        with self.assertRaises(ValidationError):
            self.company.construction_retention_account_id = receivable
        with self.assertRaises(ValidationError):
            self.company.construction_advance_account_id = self.retention_account

    def test_percentages_stay_within_the_contract(self):
        for values in ({'construction_retention_percent': -1.0},
                       {'construction_retention_percent': 101.0},
                       {'construction_retention_percent': 60.0,
                        'construction_advance_recovery_percent': 50.0}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.project.sudo().write(values)

    def test_only_an_invoicing_user_raises_it(self):
        period = self._period()
        for user in (self.manager, self.engineer, self.reader):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                period.with_user(user).action_create_client_invoice()
        self.assertFalse(period.sudo().invoice_ids)
        # and a user without the progress applications cannot reach it at all
        billing_only = self._user('prog_billing_only', 'account.group_account_invoice')
        with self.assertRaises(AccessError):
            period.with_user(billing_only).action_create_client_invoice()

    def test_the_forms_for_each_user(self):
        """The sheet loads for a site engineer without the invoice button or
        the invoices, and for an invoicing user with them; the invoice shows
        its measurement only to who can read measurements."""
        def arch(model, user):
            return self.env[model].with_user(user).get_views(
                [(False, 'form')])['views']['form']['arch']
        engineer = arch('construction.progress.period', self.engineer)
        self.assertIn('over_measure_warning', engineer)
        self.assertNotIn('action_create_client_invoice', engineer)
        self.assertNotIn('invoice_count', engineer)
        self.assertIn('action_create_client_invoice',
                      arch('construction.progress.period', self.accountant))
        self.assertIn('construction_progress_period_id', arch('account.move', self.accountant))
        billing_only = self._user('prog_billing_view', 'account.group_account_invoice')
        self.assertNotIn('construction_progress_period_id', arch('account.move', billing_only))

    def test_each_company_bills_its_own_jobs(self):
        other = self.setup_other_company(name="Northwind Builders")
        company_b = other['company']
        retention_b, advance_b = self._ipc_accounts(company_b)
        company_b.write({'construction_retention_account_id': retention_b.id,
                         'construction_advance_account_id': advance_b.id})
        engineer_b = self._user('prog_engineer_b2', 'construction_project.group_project_engineer',
                                company=company_b)
        manager_b = self._user('prog_manager_b2', 'construction_project.group_project_manager',
                               company=company_b)
        accountant_b = self._user('prog_accountant_b2', 'construction_project.group_project_reader',
                                  'account.group_account_invoice', company=company_b)
        project_b, boq_b = self._make_job(company_b, "Harbour Depot", manager_b)
        project_b.sudo().write({'construction_client_id': self.employer.id,
                                'construction_retention_percent': 10.0})
        paint_b = boq_b.line_ids.filtered(lambda l: l.code == '7.01')
        period_b = self._approved(
            self._d(1, 1), self._d(1, 31),
            [(paint_b, 10.0, project_b.construction_zone_ids.sorted('name')[0])],
            project=project_b, engineer=engineer_b, manager=manager_b)
        with self.assertRaises(AccessError):
            period_b.with_user(self.accountant).action_create_client_invoice()
        move = self._invoice(period_b, user=accountant_b)
        self.assertEqual(move.company_id, company_b)
        self.assertEqual(move.journal_id, other['default_journal_sale'])
        self.assertEqual(
            move.invoice_line_ids.filtered(lambda line: line.price_unit < 0).account_id,
            retention_b)
        self.assertEqual(move.invoice_line_ids.tax_ids,
                         other['default_tax_sale'])

    # --- the rate claimed is the rate kept ---------------------------------

    def test_a_rate_changed_on_the_bill_moves_no_submitted_measurement(self):
        january = self._period()
        self.assertAlmostEqual(january.amount_period, 400.0)
        february = self._sheet(self._d(2, 1), self._d(2, 28),
                               [(self.paint, 10.0, self.zone_a)])
        submitted = self._sheet(self._d(3, 1), self._d(3, 31),
                                [(self.paint, 5.0, self.zone_b)])
        submitted.action_submit()
        # the selling rate of the paint is raised by a data fix (an approved
        # bill is not re-priced by hand any more)
        self.paint.with_context(install_mode=True).write({'unit_price': 12.0})
        # the approved and the submitted sheets keep the rate they claimed
        paint_line = january.line_ids.filtered(lambda l: l.boq_line_id == self.paint)
        self.assertAlmostEqual(paint_line.unit_price, 10.0)
        self.assertAlmostEqual(january.amount_period, 400.0)
        self.assertAlmostEqual(submitted.amount_period, 50.0)
        # a draft follows the bill
        self.assertAlmostEqual(february.line_ids.unit_price, 12.0)
        self.assertAlmostEqual(february.amount_period, 120.0)
        # and the invoice bills what was approved
        move = self._invoice(january)
        income = self.journal.default_account_id
        self.assertAlmostEqual(self._line_on(move, income).price_unit, 400.0)
        # reopened, a sheet follows the bill again
        move.button_cancel()
        january.with_user(self.manager).action_reset_to_draft()
        self.assertAlmostEqual(paint_line.unit_price, 12.0)
        self.assertAlmostEqual(january.amount_period, 440.0)
