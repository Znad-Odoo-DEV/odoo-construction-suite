# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_subcontract_close')
class TestContractClose(SubcontractBillingCase):
    """A contract is closed once nothing is left open on it, or by a
    subcontracts administrator who has read what is."""

    def _running(self, **extra):
        contract = self._contract(**extra)
        contract.action_start()
        return contract

    def _billed(self, certificate):
        bill = self.env['account.move'].browse(
            certificate.action_create_bill()['res_id'])
        bill.action_post()
        return bill

    def test_nothing_open_closes_at_once(self):
        contract = self._running()
        blockwork = contract.item_ids.sorted('id')[0]
        self._billed(self._certificate(
            contract, [(blockwork, 40.0)], tax_invoice_date='2026-10-31'))
        self.assertIs(contract.action_close(), True)
        self.assertEqual(contract.state, 'closed')

    def test_what_is_open_is_shown_before_closing(self):
        contract = self._running(has_retention=True, retention_percent=10.0)
        blockwork = contract.item_ids.sorted('id')[0]
        approved = self._certificate(contract, [(blockwork, 40.0)])
        waiting = self._certificate(contract, [(blockwork, 10.0)],
                                    approve=False)
        action = contract.action_close()
        self.assertEqual(action['res_model'], 'construction.subcontract.close')
        self.assertEqual(action['target'], 'new')
        self.assertEqual(contract.state, 'running')
        wizard = self.env['construction.subcontract.close'].browse(action['res_id'])
        self.assertIn(waiting.display_name, wizard.open_items)
        self.assertIn(approved.display_name, wizard.open_items)
        self.assertIn("without a posted bill", wizard.open_items)
        self.assertIn("Retention held and not released", wizard.open_items)
        wizard.action_close_anyway()
        self.assertEqual(contract.state, 'closed')
        message = self.env['mail.message'].search([
            ('model', '=', 'construction.subcontract'), ('res_id', '=', contract.id),
            ('body', 'ilike', 'still open')])
        self.assertEqual(len(message), 1)
        self.assertIn(waiting.display_name, message.body)

    def test_advance_not_recovered_is_open(self):
        contract = self._running(
            has_advance=True, advance_amount=5000.0,
            advance_recovery_percent=20.0)
        blockwork = contract.item_ids.sorted('id')[0]
        self._billed(self._certificate(
            contract, [(blockwork, 40.0)], tax_invoice_date='2026-10-31'))
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_balance, 4600.0, 2)
        action = contract.action_close()
        wizard = self.env['construction.subcontract.close'].browse(action['res_id'])
        self.assertIn("Advance drawn and not recovered", wizard.open_items)
        self.assertNotIn("posted bill", wizard.open_items)
        self.assertEqual(contract.state, 'running')

    def test_only_an_administrator_closes_with_something_open(self):
        contract = self._running()
        blockwork = contract.item_ids.sorted('id')[0]
        self._certificate(contract, [(blockwork, 10.0)], approve=False)
        reader = self.env['res.users'].create({
            'name': "Site QS", 'login': 'construction_close_reader',
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('construction_subcontract.group_subcontract_user').id])],
        })
        for context in ({}, {'construction_close_confirmed': True}):
            with self.assertRaises(UserError) as caught:
                contract.with_user(reader).with_context(**context).action_close()
            self.assertIn("subcontracts administrator", str(caught.exception))
        self.assertEqual(contract.state, 'running')
