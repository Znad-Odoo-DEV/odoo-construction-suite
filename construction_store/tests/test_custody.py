# -*- coding: utf-8 -*-

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from psycopg2 import IntegrityError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger


@tagged('post_install', '-at_install', 'construction_store')
class TestCustody(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company2 = cls.env['res.company'].create({'name': "Other Contractor"})
        cls.wh = cls.env['stock.warehouse'].create(
            {'name': "Site A", 'code': 'SITA', 'company_id': cls.company.id})
        cls.drill = cls.env['product.product'].create({
            'name': "Hammer Drill", 'is_storable': True, 'tracking': 'serial'})
        cls.lot = cls.env['stock.lot'].create({
            'name': "DRL-0001", 'product_id': cls.drill.id, 'company_id': cls.company.id})
        cls.env['stock.quant']._update_available_quantity(
            cls.drill, cls.wh.lot_stock_id, 1, lot_id=cls.lot)
        cls.employee = cls.env['hr.employee'].create({'name': "Electrician One"})
        group = cls.env.ref('construction_store.group_site_storekeeper')
        cls.keeper = cls.env['res.users'].create({
            'name': "Keeper A", 'login': 'keeper_custody',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set([group.id])],
            'construction_warehouse_ids': [Command.set(cls.wh.ids)],
        })

    def _move(self, source, dest, env=None):
        env = env or self.env
        picking = env['stock.picking'].create({
            'picking_type_id': self.wh.int_type_id.id,
            'location_id': source.id,
            'location_dest_id': dest.id,
            'move_ids': [Command.create({
                'product_id': self.drill.id, 'product_uom_qty': 1,
                'location_id': source.id, 'location_dest_id': dest.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        picking.move_line_ids.lot_id = self.lot
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, 'done')

    def test_custody_location_is_unique(self):
        employee = self.employee
        location = employee._construction_custody_location(self.company)
        self.assertEqual(location.usage, 'internal')
        self.assertFalse(location.warehouse_id)
        self.assertEqual(location.location_id.name, "Custody")
        self.assertEqual(location.location_id.usage, 'view')
        self.assertEqual(employee._construction_custody_location(self.company), location)
        other = employee._construction_custody_location(self.company2)
        self.assertNotEqual(other, location)
        self.assertEqual(other.company_id, self.company2)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env['stock.location'].create({
                'name': "Second", 'usage': 'internal', 'company_id': self.company.id,
                'location_id': location.location_id.id,
                'construction_custody_employee_id': employee.id})

    def test_custody_needs_inventory_user(self):
        plain = self.env['res.users'].create({
            'name': "Clerk", 'login': 'clerk_custody',
            'group_ids': [Command.set([self.env.ref('base.group_user').id])]})
        for method in ('action_construction_hand_over', 'action_construction_return',
                       'action_construction_open_custody'):
            with self.assertRaises(AccessError):
                getattr(self.employee.with_user(plain), method)()
        self.assertFalse(self.env['stock.location'].search(
            [('construction_custody_employee_id', '=', self.employee.id)]))
        self.assertTrue(self.employee.with_user(self.keeper).action_construction_hand_over())

    def test_hand_over_and_return(self):
        employee = self.employee
        store = self.wh.lot_stock_id
        custody = employee._construction_custody_location(self.company)
        self.assertEqual(employee.construction_custody_count, 0)

        # The storekeeper hands the drill over, through the action the button opens.
        keeper_employee = employee.with_user(self.keeper)
        action = keeper_employee.action_construction_hand_over()
        ctx = action['context']
        self.assertEqual(ctx['default_location_id'], store.id)
        self.assertEqual(ctx['default_location_dest_id'], custody.id)
        self.assertEqual(ctx['default_picking_type_id'], self.wh.int_type_id.id)
        self._move(store, custody, env=self.env(user=self.keeper))

        Quant = self.env['stock.quant']
        self.assertEqual(Quant._get_available_quantity(self.drill, custody, lot_id=self.lot, strict=True), 1)
        self.assertEqual(Quant._get_available_quantity(self.drill, store, lot_id=self.lot, strict=True), 0)
        employee.invalidate_recordset()
        self.assertEqual(employee.construction_custody_count, 1)

        listing = employee.action_construction_open_custody()
        quants = Quant.search(listing['domain'])
        self.assertEqual(quants.lot_id, self.lot)
        self.assertEqual(quants.quantity, 1)
        self.assertTrue(quants.in_date)

        # Open custody warns when the employee is archived.
        employee.active = False
        self.assertEqual(employee.construction_custody_count, 1)

        # Back to the store.
        employee.active = True
        back = employee.action_construction_return()
        self.assertEqual(back['context']['default_location_id'], custody.id)
        self._move(custody, store)
        self.assertEqual(Quant._get_available_quantity(self.drill, store, lot_id=self.lot, strict=True), 1)
        self.assertEqual(Quant._get_available_quantity(self.drill, custody, lot_id=self.lot, strict=True), 0)
        employee.invalidate_recordset()
        self.assertEqual(employee.construction_custody_count, 0)

    def test_site_forecast_excludes_custody(self):
        custody = self.employee._construction_custody_location(self.company)
        self._move(self.wh.lot_stock_id, custody)
        in_store = self.env['stock.quant'].search([
            ('product_id', '=', self.drill.id),
            ('location_id', 'child_of', self.wh.view_location_id.id)])
        self.assertFalse(in_store.filtered(lambda q: q.quantity > 0))
        self.drill.invalidate_recordset()
        self.assertEqual(self.drill.with_context(warehouse_id=self.wh.id).qty_available, 0)

    def test_custody_view_form(self):
        view = self.env['hr.employee'].get_view(self.env.ref('hr.view_employee_form').id)
        self.assertIn('action_construction_hand_over', view['arch'])
        self.assertIn('construction_custody_count', view['arch'])
