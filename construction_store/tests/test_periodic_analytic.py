# -*- coding: utf-8 -*-
"""Periodic materials: the bill is the project's cost; a transfer between two
projects' stores moves it, in analytic only.

Blocks are valued periodically at 10 a piece; cement (the common case's
category) is perpetual. Cedar Tower keeps the main store, Harbour Villas a
store of its own, each project with its analytic account.
"""
from odoo import Command, fields
from odoo.tests import tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestPeriodicAnalytic(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        periodic = cls.env['product.category'].create({
            'name': "Site Materials, periodic (test)",
            'property_valuation': 'periodic', 'property_cost_method': 'average'})
        cls.blocks = cls.env['product.product'].create({
            'name': "Block 200 mm (test)", 'is_storable': True,
            'categ_id': periodic.id, 'uom_id': cls.units.id,
            'standard_price': 10.0})
        cls.free_sample = cls.env['product.product'].create({
            'name': "Free sample tile (test)", 'is_storable': True,
            'categ_id': periodic.id, 'uom_id': cls.units.id,
            'standard_price': 0.0})
        for product in (cls.blocks, cls.free_sample, cls.cement):
            cls._put_in_stock(product, 100.0)

        cls.stock_location.construction_project_id = cls.project
        plan = cls.analytic.plan_id
        cls.other_analytic = cls.env['account.analytic.account'].create({
            'name': "Harbour Villas", 'plan_id': plan.id,
            'company_id': cls.company.id})
        cls.other_project.account_id = cls.other_analytic
        cls.warehouse_b = cls.env['stock.warehouse'].create({
            'name': "Marina Store", 'code': 'MRNC', 'company_id': cls.company.id})
        cls.store_b = cls.warehouse_b.lot_stock_id
        cls.store_b.construction_project_id = cls.other_project
        cls.yard = cls.env['stock.location'].create({
            'name': "Unassigned Yard", 'usage': 'internal',
            'company_id': cls.company.id})

    def _move(self, product, source, destination, quantity):
        move = self.env['stock.move'].create({
            'product_id': product.id, 'product_uom_qty': quantity,
            'product_uom': product.uom_id.id,
            'location_id': source.id, 'location_dest_id': destination.id,
        })
        move._action_confirm()
        move._action_assign()
        move.quantity = quantity
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        return move

    def _transfer(self, product, destination, quantity):
        """An internal transfer from the main store, validated."""
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.int_type_id.id,
            'location_id': self.stock_location.id,
            'location_dest_id': destination.id,
            'move_ids': [Command.create({
                'product_id': product.id, 'product_uom_qty': quantity,
                'product_uom': product.uom_id.id,
                'location_id': self.stock_location.id,
                'location_dest_id': destination.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        return picking.move_ids

    def _balance(self, account, product):
        lines = self.env['account.analytic.line'].search([
            ('account_id', '=', account.id), ('product_id', '=', product.id)])
        return sum(lines.mapped('amount')), sum(lines.mapped('unit_amount'))

    def test_periodic_consumption_makes_no_analytic_line(self):
        picking = self._consumption(quantity=3.0, product=self.blocks)
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.move_ids.analytic_account_line_ids)
        self.assertFalse(picking.move_ids.construction_transfer_analytic_line_ids)
        self.assertEqual(self._balance(self.analytic, self.blocks), (0.0, 0.0))

    def test_perpetual_consumption_keeps_odoo_analytic(self):
        picking = self._consumption(quantity=4.0, product=self.cement)
        picking.button_validate()
        move = picking.move_ids
        self.assertTrue(move.analytic_account_line_ids)
        self.assertAlmostEqual(self._balance(self.analytic, self.cement)[0], -20.0, 2)
        # Turned periodic afterwards, the line made at the issue is left alone.
        self.category.property_valuation = 'periodic'
        move.sudo()._create_analytic_move()
        self.assertAlmostEqual(self._balance(self.analytic, self.cement)[0], -20.0, 2)

    def test_transfer_moves_the_cost(self):
        move = self._transfer(self.blocks, self.store_b, 4.0)
        self.assertTrue(move.reference)
        lines = move.construction_transfer_analytic_line_ids
        self.assertEqual(len(lines), 2)
        giver = lines.filtered(lambda l: l.account_id == self.analytic)
        receiver = lines.filtered(lambda l: l.account_id == self.other_analytic)
        self.assertAlmostEqual(giver.amount, 40.0, 2)
        self.assertAlmostEqual(giver.unit_amount, -4.0, 2)
        self.assertAlmostEqual(receiver.amount, -40.0, 2)
        self.assertAlmostEqual(receiver.unit_amount, 4.0, 2)
        for line in lines:
            self.assertEqual(line.product_id, self.blocks)
            self.assertEqual(line.product_uom_id, self.units)
            self.assertEqual(line.name, move.reference)
            self.assertEqual(line.company_id, self.company)
            self.assertEqual(line.category, 'picking_entry')
            self.assertEqual(line.date, fields.Date.context_today(move, move.date))
        # Not on the lines stock_account keeps for itself.
        self.assertFalse(move.analytic_account_line_ids)

        # Sent back: the transfer reverses itself.
        back = self._move(self.blocks, self.store_b, self.stock_location, 4.0)
        self.assertEqual(len(back.construction_transfer_analytic_line_ids), 2)
        self.assertEqual(self._balance(self.analytic, self.blocks), (0.0, 0.0))
        self.assertEqual(self._balance(self.other_analytic, self.blocks), (0.0, 0.0))

    def test_changed_done_quantity_rebuilds_the_lines(self):
        move = self._move(self.blocks, self.stock_location, self.store_b, 4.0)
        move.quantity = 3.0
        self.assertEqual(len(move.construction_transfer_analytic_line_ids), 2)
        self.assertAlmostEqual(self._balance(self.analytic, self.blocks)[0], 30.0, 2)
        self.assertAlmostEqual(self._balance(self.other_analytic, self.blocks)[0], -30.0, 2)
        # A done line cannot be deleted; its quantity brought to zero, the
        # transfer moved nothing and its analytic lines go.
        lines = move.construction_transfer_analytic_line_ids
        move.quantity = 0.0
        self.assertFalse(lines.exists())
        self.assertFalse(move.construction_transfer_analytic_line_ids)
        self.assertEqual(self._balance(self.analytic, self.blocks), (0.0, 0.0))

    def test_move_without_transfer_is_named_by_its_product(self):
        move = self._move(self.blocks, self.stock_location, self.store_b, 1.0)
        self.assertFalse(move.reference)
        self.assertEqual(set(move.construction_transfer_analytic_line_ids.mapped('name')),
                         {self.blocks.display_name})

    def test_what_is_not_a_transfer_between_projects(self):
        to_yard = self._move(self.blocks, self.stock_location, self.yard, 5.0)
        self.assertFalse(to_yard.construction_transfer_analytic_line_ids)
        free = self._move(self.free_sample, self.stock_location, self.store_b, 5.0)
        self.assertFalse(free.construction_transfer_analytic_line_ids)
        perpetual = self._move(self.cement, self.stock_location, self.store_b, 5.0)
        self.assertFalse(perpetual.construction_transfer_analytic_line_ids)
        self.assertEqual(self._balance(self.other_analytic, self.cement), (0.0, 0.0))
        # A project with no analytic account cannot be charged: nothing.
        self.other_project.account_id = False
        no_account = self._move(self.blocks, self.stock_location, self.store_b, 2.0)
        self.assertFalse(no_account.construction_transfer_analytic_line_ids)
