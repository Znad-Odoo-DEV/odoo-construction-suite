# -*- coding: utf-8 -*-
"""A purchase order line names the BOQ item; the receipt and the bill carry it."""
from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestBoqPurchase(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.scaffold_hire = cls.env['product.product'].create({
            'name': "Scaffolding hire (test)", 'type': 'service',
            'purchase_method': 'purchase'})
        cls.tie_wire = cls.env['product.product'].create({
            'name': "Tie wire (test)", 'type': 'consu', 'is_storable': False})

    def _order(self, lines, project=None):
        order = self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'project_id': (project or self.project).id,
            'order_line': [Command.create({
                'product_id': product.id, 'product_qty': qty,
                'price_unit': price, 'construction_boq_line_id': item.id,
                'tax_ids': [Command.clear()],
            }) for product, qty, price, item in lines],
        })
        order.button_confirm()
        return order

    def test_receipt_and_bill_carry_the_item(self):
        order = self._order([
            (self.scaffold_hire, 1.0, 300.0, self.item_block),
            (self.tie_wire, 10.0, 2.0, self.item_block),
            (self.cement, 10.0, 5.0, self.item_plaster),
        ])
        receipt = order.picking_ids
        self.assertEqual(len(receipt), 1)
        by_product = {move.product_id: move for move in receipt.move_ids}
        self.assertEqual(by_product[self.tie_wire].construction_boq_line_id, self.item_block)
        self.assertEqual(by_product[self.cement].construction_boq_line_id, self.item_plaster)
        receipt.button_validate()
        self.assertEqual(receipt.state, 'done')

        bill = self._bill_from(order)
        items = {line.product_id: line.construction_boq_line_id for line in bill.invoice_line_ids}
        self.assertEqual(items[self.scaffold_hire], self.item_block)
        self.assertEqual(items[self.tie_wire], self.item_block)
        self.assertEqual(items[self.cement], self.item_plaster)

        # What is not stocked lands on the item through the bill ...
        self.assertAlmostEqual(self._report(self.item_block).amount_purchases, 320.0, 2)
        # ... a stocked product does not: it is counted when it is issued.
        self.assertAlmostEqual(self._report(self.item_plaster).amount_purchases, 0.0, 2)

        # A refund made from the bill comes off the same item.
        reversal = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=bill.ids).create({
                'journal_id': bill.journal_id.id})
        refund = self.env['account.move'].browse(reversal.refund_moves()['res_id'])
        refund.invoice_line_ids.filtered(
            lambda l: l.product_id == self.scaffold_hire).quantity = 0.5
        refund.action_post()
        self.assertEqual(
            refund.invoice_line_ids.filtered(
                lambda l: l.product_id == self.scaffold_hire).construction_boq_line_id,
            self.item_block)
        self.assertAlmostEqual(
            self._report(self.item_block).amount_purchases, 320.0 - 150.0 - 20.0, 2)

    def test_draft_bill_counts_nothing(self):
        order = self._order([(self.scaffold_hire, 1.0, 300.0, self.item_block)])
        order.action_create_invoice()
        self.assertEqual(order.invoice_ids.state, 'draft')
        self.assertAlmostEqual(self._report(self.item_block).amount_purchases, 0.0, 2)

    def test_item_of_another_project_is_refused(self):
        with self.assertRaises(ValidationError):
            self._order([(self.scaffold_hire, 1.0, 300.0, self.other_item)])
