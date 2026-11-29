# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install', 'construction_store')
class TestSiteAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company2 = cls.env['res.company'].create({'name': "Other Contractor"})
        Warehouse = cls.env['stock.warehouse']
        cls.wh_a = Warehouse.create({'name': "Site A", 'code': 'SITA', 'company_id': cls.company.id})
        cls.wh_b = Warehouse.create({'name': "Site B", 'code': 'SITB', 'company_id': cls.company.id})
        cls.wh_c = Warehouse.create({'name': "Site C", 'code': 'SITC', 'company_id': cls.company2.id})
        cls.product = cls.env['product.product'].create({
            'name': "Cable", 'is_storable': True})
        cls.supplier = cls.env.ref('stock.stock_location_suppliers')
        cls.production = cls.env['stock.location'].search(
            [('usage', '=', 'production'), ('company_id', 'in', (cls.company.id, False))], limit=1)
        # The consumption type of a site, as the stores have it.
        cls.cons_a = cls._cons_type(cls.wh_a)
        cls.cons_b = cls._cons_type(cls.wh_b)

        group = cls.env.ref('construction_store.group_site_storekeeper')
        cls.keeper = cls.env['res.users'].create({
            'name': "Keeper A", 'login': 'keeper_a',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set([group.id])],
            'construction_warehouse_ids': [Command.set(cls.wh_a.ids)],
        })
        # Listed on a warehouse of another company he cannot enter.
        cls.keeper_two = cls.env['res.users'].create({
            'name': "Keeper AC", 'login': 'keeper_ac',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set([group.id])],
            'construction_warehouse_ids': [Command.set((cls.wh_a | cls.wh_c).ids)],
        })
        cls.manager = cls.env['res.users'].create({
            'name': "Stock Manager", 'login': 'stock_mgr',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set([cls.env.ref('stock.group_stock_manager').id])],
            'construction_warehouse_ids': [Command.set(cls.wh_a.ids)],
        })

        # Stock and a receipt waiting in each of A and B (made as the superuser).
        cls.picking_b = cls._receipt(cls.wh_b, 5)
        cls.picking_b.action_confirm()
        cls.env['stock.quant']._update_available_quantity(cls.product, cls.wh_a.lot_stock_id, 10)
        cls.env['stock.quant']._update_available_quantity(cls.product, cls.wh_b.lot_stock_id, 7)

    @classmethod
    def _cons_type(cls, warehouse):
        return cls.env['stock.picking.type'].create({
            'name': "Consumption", 'code': 'outgoing', 'sequence_code': 'CONS',
            'warehouse_id': warehouse.id, 'company_id': warehouse.company_id.id,
            'default_location_src_id': warehouse.lot_stock_id.id,
            'default_location_dest_id': cls.production.id,
        })

    @classmethod
    def _receipt(cls, warehouse, qty, env=None):
        env = env or cls.env
        picking = env['stock.picking'].create({
            'picking_type_id': warehouse.in_type_id.id,
            'location_id': cls.supplier.id,
            'location_dest_id': warehouse.lot_stock_id.id,
            'move_ids': [Command.create({
                'product_id': cls.product.id, 'product_uom_qty': qty,
                'location_id': cls.supplier.id,
                'location_dest_id': warehouse.lot_stock_id.id,
            })],
        })
        return picking

    def _validate(self, picking):
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        picking.button_validate()
        self.assertEqual(picking.state, 'done')

    def test_receipt_in_own_store(self):
        env = self.env(user=self.keeper)
        picking = self._receipt(self.wh_a, 4, env=env)
        self._validate(picking)
        qty = self.env['stock.quant']._get_available_quantity(
            self.product, self.wh_a.lot_stock_id)
        self.assertEqual(qty, 14)

    def test_consumption_in_own_store(self):
        env = self.env(user=self.keeper)
        picking = env['stock.picking'].create({
            'picking_type_id': self.cons_a.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'location_dest_id': self.production.id,
            'move_ids': [Command.create({
                'product_id': self.product.id, 'product_uom_qty': 3,
                'location_id': self.wh_a.lot_stock_id.id,
                'location_dest_id': self.production.id,
            })],
        })
        self._validate(picking)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            self.product, self.wh_a.lot_stock_id), 7)

    def test_inventory_count_in_own_store(self):
        env = self.env(user=self.keeper)
        quant = env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': self.product.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'inventory_quantity': 12,
        })
        quant.action_apply_inventory()
        self.assertEqual(self.env['stock.quant']._get_available_quantity(
            self.product, self.wh_a.lot_stock_id), 12)

    def test_reservation_in_own_store(self):
        env = self.env(user=self.keeper)
        picking = env['stock.picking'].create({
            'picking_type_id': self.cons_a.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'location_dest_id': self.production.id,
            'move_ids': [Command.create({
                'product_id': self.product.id, 'product_uom_qty': 2,
                'location_id': self.wh_a.lot_stock_id.id,
                'location_dest_id': self.production.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.state, 'assigned')
        self.assertEqual(picking.move_line_ids.quantity, 2)

    def test_other_store_is_hidden(self):
        env = self.env(user=self.keeper)
        self.assertFalse(env['stock.picking'].search([('id', '=', self.picking_b.id)]))
        self.assertFalse(env['stock.quant'].search(
            [('location_id', 'child_of', self.wh_b.lot_stock_id.id)]))
        self.assertEqual(env['stock.warehouse'].search(
            [('company_id', '=', self.company.id)]), self.wh_a)
        self.assertFalse(env['stock.picking.type'].search(
            [('warehouse_id', '=', self.wh_b.id)]))
        with self.assertRaises(AccessError):
            self.picking_b.with_user(self.keeper).read(['name'])
        with self.assertRaises(AccessError):
            self.picking_b.with_user(self.keeper).write({'note': 'x'})
        with self.assertRaises(AccessError):
            env['stock.picking'].create({
                'picking_type_id': self.wh_b.in_type_id.id,
                'location_id': self.supplier.id,
                'location_dest_id': self.wh_b.lot_stock_id.id,
            })
        # B's moves are hidden, A's are not.
        self.assertFalse(env['stock.move'].search([('picking_id', '=', self.picking_b.id)]))

    def test_locations_without_warehouse_stay_readable(self):
        env = self.env(user=self.keeper)
        self.assertTrue(env['stock.location'].search([('id', '=', self.supplier.id)]))
        self.assertTrue(env['stock.location'].search([('id', '=', self.production.id)]))
        self.assertTrue(env['stock.location'].search([('id', '=', self.wh_a.lot_stock_id.id)]))
        # Another store's location can be read, to send to it, never changed.
        location_b = self.wh_b.lot_stock_id.with_user(self.keeper)
        self.assertTrue(env['stock.location'].search([('id', '=', location_b.id)]))
        with self.assertRaises(AccessError):
            location_b.write({'name': "Renamed"})
        # Nor are B's views or its company's other locations exposed beyond internal ones.
        self.assertFalse(env['stock.location'].search([('id', '=', self.wh_b.view_location_id.id)]))

    def test_transfer_to_another_store(self):
        keeper_b = self.env['res.users'].create({
            'name': "Keeper B", 'login': 'keeper_b',
            'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.set([self.env.ref('construction_store.group_site_storekeeper').id])],
            'construction_warehouse_ids': [Command.set(self.wh_b.ids)],
        })
        env = self.env(user=self.keeper)
        picking = env['stock.picking'].create({
            'picking_type_id': self.wh_a.int_type_id.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'location_dest_id': self.wh_b.lot_stock_id.id,
            'move_ids': [Command.create({
                'product_id': self.product.id, 'product_uom_qty': 4,
                'location_id': self.wh_a.lot_stock_id.id,
                'location_dest_id': self.wh_b.lot_stock_id.id,
            })],
        })
        self._validate(picking)
        Quant = self.env['stock.quant']
        self.assertEqual(Quant._get_available_quantity(self.product, self.wh_a.lot_stock_id), 6)
        self.assertEqual(Quant._get_available_quantity(self.product, self.wh_b.lot_stock_id), 11)
        # The sender still does not see B's stock.
        self.assertFalse(env['stock.quant'].search(
            [('location_id', '=', self.wh_b.lot_stock_id.id)]))
        # The receiver reads what came in, with its lines, and cannot change it.
        env_b = self.env(user=keeper_b)
        incoming = env_b['stock.picking'].search([('id', '=', picking.id)])
        self.assertEqual(incoming, picking)
        self.assertEqual(incoming.move_ids.quantity, 4)
        self.assertEqual(incoming.move_line_ids.quantity, 4)
        self.assertTrue(incoming.picking_type_id.display_name)
        with self.assertRaises(AccessError):
            picking.with_user(keeper_b).write({'note': 'x'})
        # What B received from its vendor is still not A's to see.
        self.assertFalse(env['stock.picking'].search([('id', '=', self.picking_b.id)]))

    def test_manager_sees_both(self):
        env = self.env(user=self.manager)
        self.assertEqual(
            env['stock.warehouse'].search([('id', 'in', (self.wh_a | self.wh_b).ids)]),
            self.wh_a | self.wh_b)
        self.assertTrue(env['stock.picking'].search([('id', '=', self.picking_b.id)]))
        self.assertEqual(env['stock.quant'].search([
            ('product_id', '=', self.product.id),
            ('location_id', 'in', (self.wh_a | self.wh_b).lot_stock_id.ids)]).mapped('location_id'),
            (self.wh_a | self.wh_b).lot_stock_id)

    def test_multi_company(self):
        # Listed on C's warehouse but not allowed in C's company: nothing of C shows.
        env = self.env(user=self.keeper_two)
        self.assertFalse(env['stock.warehouse'].search([('id', '=', self.wh_c.id)]))
        self.assertEqual(env['stock.warehouse'].search([]), self.wh_a)
        picking_c = self._receipt(self.wh_c, 1)
        self.assertFalse(env['stock.picking'].search([('id', '=', picking_c.id)]))
        # And a keeper of A does not see B's company-mate through the other company.
        self.assertFalse(self.env(user=self.keeper)['stock.picking'].search(
            [('id', '=', picking_c.id)]))
