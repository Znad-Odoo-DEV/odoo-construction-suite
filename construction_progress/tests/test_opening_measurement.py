# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import ConstructionInvoiceCommon


@tagged('post_install', '-at_install')
class TestOpeningMeasurement(ConstructionInvoiceCommon):
    """The work done and billed outside Odoo before client billing started:
    counted as earned, never invoiced, counted as billed by the accrual."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env['account.account'].with_company(cls.company)
        cls.asset_account = Account.create({
            'name': "Contract assets", 'code': '132800',
            'account_type': 'asset_current'})
        cls.liability_account = Account.create({
            'name': "Contract liabilities", 'code': '212800',
            'account_type': 'liability_current'})
        cls.company.write({
            'construction_contract_asset_account_id': cls.asset_account.id,
            'construction_contract_liability_account_id': cls.liability_account.id,
            'construction_accrual_journal_id': cls.company_data['default_journal_misc'].id,
        })
        cls.revenue = cls.journal.default_account_id
        cls.bookkeeper = cls._user('prog_bookkeeper', 'account.group_account_user')

    def _opening(self, billed=90.0, quantity=10.0):
        """The opening measurement of January: 10 m2 of paint, 100 of work,
        marked as the opening on its draft and approved."""
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, quantity, self.zone_a)])
        sheet.write({'is_opening': True, 'opening_billed_amount': billed})
        sheet.action_submit()
        sheet.with_user(self.manager).action_approve()
        return sheet

    def _next(self):
        """February: 5 m2 of paint, 50 of work."""
        return self._approved(self._d(2, 1), self._d(2, 28),
                              [(self.paint, 5.0, self.zone_a)])

    def _figures_at(self, day):
        wizard = self.env['construction.revenue.accrual'].with_user(self.bookkeeper).create({
            'date': day, 'project_ids': [Command.set(self.project.ids)]})
        return wizard._construction_accrual_figures()[self.project.id]

    # --- never invoiced -----------------------------------------------------

    def test_opening_cannot_be_invoiced(self):
        opening = self._opening()
        self.assertTrue(opening.is_opening)
        with self.assertRaises(UserError):
            opening.with_user(self.accountant).action_create_client_invoice()
        self.assertFalse(opening.with_user(self.accountant).invoice_ids)

    def test_normal_measurement_is_unaffected(self):
        period = self._period()
        self.assertFalse(period.is_opening)
        self.assertEqual(period.opening_billed_amount, 0.0)
        move = self._invoice(period)
        self.assertEqual(move.construction_progress_period_id, period)

    def test_later_measurement_invoices_only_its_own_work(self):
        self._opening()
        period = self._next()
        self.assertEqual(period.amount_previous, 100.0)
        move = self._invoice(period)
        line = self._line_on(move, self.revenue)
        self.assertEqual(line.price_unit * line.quantity, 50.0)

    def test_opening_figures_are_locked_once_submitted(self):
        opening = self._opening()
        with self.assertRaises(UserError):
            opening.write({'opening_billed_amount': 10.0})
        opening.with_user(self.manager).action_reset_to_draft()
        opening.write({'opening_billed_amount': 10.0})
        self.assertEqual(opening.opening_billed_amount, 10.0)

    # --- one, and first -----------------------------------------------------

    def test_a_second_opening_is_refused(self):
        self._opening()
        sheet = self._sheet(self._d(2, 1), self._d(2, 28),
                            [(self.paint, 5.0, self.zone_a)])
        with self.assertRaises(ValidationError):
            sheet.write({'is_opening': True})

    def test_a_rejected_opening_does_not_count(self):
        first = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 10.0, self.zone_a)])
        first.write({'is_opening': True})
        first.action_submit()
        first.with_user(self.manager).action_reject()
        second = self._sheet(self._d(1, 1), self._d(1, 31),
                             [(self.paint, 10.0, self.zone_a)])
        second.write({'is_opening': True})
        self.assertTrue(second.is_opening)

    def test_an_opening_after_another_measurement_is_refused(self):
        self._period()
        late = self._sheet(self._d(2, 1), self._d(2, 28),
                           [(self.paint, 5.0, self.zone_a)])
        with self.assertRaises(ValidationError):
            late.write({'is_opening': True})

    def test_a_measurement_before_the_opening_is_refused(self):
        self._opening()
        with self.assertRaises(ValidationError):
            self._sheet(self._d(1, 1, 2025), self._d(12, 31, 2025),
                        [(self.paint, 1.0, self.zone_a)])

    # --- the accrual --------------------------------------------------------

    def test_accrual_counts_what_the_opening_billed(self):
        self._opening(billed=90.0)
        self._next()
        figures = self._figures_at(self._d(1, 31))
        self.assertEqual(figures['earned'], 100.0)
        self.assertEqual(figures['billed'], 90.0)
        self.assertEqual(figures['difference'], 10.0)
        figures = self._figures_at(self._d(2, 28))
        self.assertEqual(figures['earned'], 150.0)
        self.assertEqual(figures['billed'], 90.0)
        self.assertEqual(figures['difference'], 60.0)

    def test_accrual_without_opening_is_unchanged(self):
        self._period()
        figures = self._figures_at(self._d(1, 31))
        self.assertEqual(figures['billed'], 0.0)
        self.assertEqual(figures['difference'], 400.0)
