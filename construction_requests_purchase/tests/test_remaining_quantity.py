# -*- coding: utf-8 -*-

from odoo import Command
from odoo.tests import tagged

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_subcontract_remaining_quantity')
class TestRemainingQuantity(SubcontractBillingCase):
    """The order commits what is still to come, not work already billed."""

    def _hand_bill(self, certificate, post=True, cancel=False):
        """A bill typed by hand from the certificate: no purchase line."""
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.partner.id,
            'invoice_date': '2026-10-31',
            'construction_request_id': certificate.id,
            'invoice_line_ids': [Command.create({
                'name': "Typed from the certificate", 'quantity': 1.0,
                'price_unit': 100.0, 'account_id': self.expense_account.id})],
        })
        if post:
            bill.action_post()
        if cancel:
            bill.button_cancel()
        return bill

    def _items(self):
        return self._contract(items=[
            {'name': "Blockwork", 'quantity': 10.0, 'unit_price': 50.0,
             'account_id': self.expense_account.id},
            {'name': "Plaster", 'quantity': 4.0, 'unit_price': 100.0},
        ])

    def _ordered(self, contract):
        return {line.construction_item_id.name: line.product_qty
                for line in contract.purchase_order_id.order_line}

    def test_history_is_taken_off_and_new_certificates_do_not_change_it(self):
        contract = self._items()
        blockwork, plaster = contract.item_ids.sorted('id')
        old = self._certificate(contract, [(blockwork, 3.0)])
        self._hand_bill(old)
        contract.action_create_purchase_order()
        self.assertEqual(self._ordered(contract),
                         {"Blockwork": 7.0, "Plaster": 4.0})
        # a new certificate billed through the button receives on the order
        new = self._certificate(contract, [(blockwork, 2.0)])
        new.action_create_bill()
        line = contract.purchase_order_id.order_line.filtered(
            lambda l: l.construction_item_id == blockwork)
        self.assertEqual(line.qty_received, 2.0)
        self.assertEqual(line.product_qty, 7.0)
        # asking again changes nothing and says nothing
        before = self.env['mail.message'].search_count([])
        contract.action_create_purchase_order()
        self.assertEqual(self._ordered(contract),
                         {"Blockwork": 7.0, "Plaster": 4.0})
        self.assertEqual(self.env['mail.message'].search_count([]), before)

    def test_billed_through_the_order_is_not_subtracted(self):
        contract = self._items()
        blockwork = contract.item_ids.sorted('id')[0]
        contract.action_create_purchase_order()
        self._certificate(contract, [(blockwork, 3.0)]).action_create_bill()
        self.assertFalse(contract._construction_certified_outside_order())
        self.assertEqual(self._ordered(contract)["Blockwork"], 10.0)

    def test_draft_and_cancelled_bills_are_not_subtracted(self):
        contract = self._items()
        blockwork, plaster = contract.item_ids.sorted('id')
        drafted = self._certificate(contract, [(blockwork, 3.0)])
        self._hand_bill(drafted, post=False)
        cancelled = self._certificate(contract, [(plaster, 1.0)])
        self._hand_bill(cancelled, cancel=True)
        self._certificate(contract, [(plaster, 2.0)])  # not billed at all
        contract.action_create_purchase_order()
        self.assertEqual(self._ordered(contract),
                         {"Blockwork": 10.0, "Plaster": 4.0})

    def test_not_approved_certificate_is_not_subtracted(self):
        contract = self._items()
        blockwork = contract.item_ids.sorted('id')[0]
        draft = self._certificate(contract, [(blockwork, 3.0)], approve=False)
        self._hand_bill(draft)
        contract.action_create_purchase_order()
        self.assertEqual(self._ordered(contract)["Blockwork"], 10.0)

    def test_progress_contract_counts_the_equivalent_quantity(self):
        contract = self._contract(
            on_progressive=True, progressive_percent=0.65,
            has_retention=True, retention_percent=10.0,
            has_advance=True, advance_recovery_percent=20.0,
            items=[{'name': "Doors", 'quantity': 46.0, 'unit_price': 7080.0,
                    'account_id': self.expense_account.id}])
        doors = contract.item_ids
        certificate = self._certificate(contract, [
            {'item': doors, 'quantity': 46.0, 'percent': 11.0}])
        self._hand_bill(certificate)
        contract.action_create_purchase_order()
        # 46 x 11% / 0.65 = 7.78 doors done: 38.22 left
        self.assertEqual(self._ordered(contract), {"Doors": 38.22})

    def test_work_beyond_the_item_leaves_nothing_to_come(self):
        contract = self._items()
        blockwork = contract.item_ids.sorted('id')[0]
        self._hand_bill(self._certificate(contract, [(blockwork, 10.0)]))
        contract.action_create_purchase_order()
        self.assertEqual(self._ordered(contract)["Blockwork"], 0.0)

    def test_rate_only_stays_zero(self):
        contract = self._contract(contract_type='rate_only', items=[
            {'name': "Crane hire", 'quantity': 0.0, 'unit_price': 9000.0}])
        item = contract.item_ids
        self._hand_bill(self._certificate(contract, [(item, 5.0)]))
        contract.action_create_purchase_order()
        self.assertEqual(contract.purchase_order_id.order_line.product_qty, 0.0)

    def test_item_added_later_is_ordered_less_its_history(self):
        contract = self._items()
        contract.action_create_purchase_order()
        contract.write({'item_ids': [Command.create({
            'name': "Screed", 'quantity': 5.0, 'unit_price': 20.0,
            'sector_ids': [Command.create({
                'name': "Block A", 'quantity': 5.0, 'unit_price': 20.0})]})]})
        screed = contract.item_ids.filtered(lambda i: i.name == "Screed")
        self._hand_bill(self._certificate(contract, [(screed, 2.0)]))
        contract.action_create_purchase_order()
        self.assertEqual(self._ordered(contract)["Screed"], 3.0)
