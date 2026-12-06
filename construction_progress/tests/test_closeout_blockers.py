# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import ConstructionInvoiceCommon


@tagged('post_install', '-at_install')
class TestCloseoutBlockers(ConstructionInvoiceCommon):
    """What the client side of a job keeps open: retention, advance, draft
    invoices and accrual entries; and the retention that waits for practical
    completion."""

    def _release(self, amount):
        action = self.project.with_user(
            self.accountant).action_open_construction_retention_release()
        wizard = self.env[action['res_model']].with_user(
            self.accountant).with_context(action['context']).create({})
        wizard.amount = amount
        return wizard

    def _reasons(self, text):
        return [r for r in self.project._construction_close_blockers() if text in r]

    def test_a_clear_job_has_no_client_blocker(self):
        self.assertFalse(self.project._construction_close_blockers())

    def test_draft_client_invoices_block(self):
        self._invoice(self._period(1))
        self.assertEqual(self._reasons("draft client invoice"),
                         ["1 draft client invoice(s)"])

    def test_retention_left_to_release_blocks(self):
        move = self._invoice(self._period(1))
        move.with_user(self.accountant).action_post()
        reasons = self._reasons("retention of")
        self.assertEqual(len(reasons), 1)
        self.assertIn("left to release", reasons[0])
        self.assertIn("40.00", reasons[0].replace(",", ""))

    def test_advance_left_to_recover_blocks(self):
        self._advance_invoice()
        reasons = self._reasons("advance of")
        self.assertEqual(len(reasons), 1)
        self.assertIn("left to recover", reasons[0])

    def test_draft_accrual_entries_block(self):
        asset, liability = self.env['account.account'].with_company(
            self.company).create([
                {'name': "Contract assets", 'code': '132801',
                 'account_type': 'asset_current'},
                {'name': "Contract liabilities", 'code': '212801',
                 'account_type': 'liability_current'}])
        self.company.write({
            'construction_contract_asset_account_id': asset.id,
            'construction_contract_liability_account_id': liability.id,
            'construction_accrual_journal_id': self.company_data['default_journal_misc'].id,
        })
        self._period(1)
        bookkeeper = self._user('prog_bookkeeper2', 'account.group_account_user')
        self.env['construction.revenue.accrual'].with_user(bookkeeper).create({
            'date': self._d(1, 31),
            'project_ids': [Command.set(self.project.ids)],
        }).action_create_entries()
        reasons = self._reasons("accrual")
        self.assertEqual(reasons, ["2 draft revenue accrual entry(ies)"])

    def test_the_close_wizard_lists_them_and_closes_with_a_reason(self):
        self._invoice(self._period(1))
        with self.assertRaises(UserError):
            self.project.with_user(self.manager).action_construction_close()
        action = self.project.with_user(self.manager).action_construction_close_button()
        wizard = self.env[action['res_model']].with_user(self.manager).with_context(
            action['context']).create({'reason': "Employer took over"})
        self.assertIn("draft client invoice", wizard.blockers)
        wizard.action_confirm()
        self.assertTrue(self.project.construction_date_closed)

    # --- retention and practical completion -------------------------------

    def test_retention_is_not_released_before_practical_completion(self):
        self._invoice(self._period(1)).with_user(self.accountant).action_post()
        project = self.project.sudo()
        today = fields.Date.context_today(project)
        for completion in (False, today + timedelta(days=5)):
            project.construction_date_practical_completion = completion
            with self.subTest(completion=completion), \
                    self.assertRaisesRegex(UserError, "practical completion"):
                self._release(10.0).action_create_invoice()
        project.construction_date_practical_completion = today
        self.assertTrue(self._release(10.0).action_create_invoice())
