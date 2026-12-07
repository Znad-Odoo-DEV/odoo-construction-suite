# -*- coding: utf-8 -*-
"""A consumption of a material of the approved bill waits for a site engineer.

Cement is on the approved bill of Cedar Tower (a material of item 3.01), sand
is not. The storekeeper validates, the engineer approves from his list, the
storekeeper validates again; an engineer reads the consumptions and nothing
else of the stores.
"""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestConsumptionApproval(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sand = cls.env['product.product'].create({
            'name': "Sand (test)", 'is_storable': True,
            'categ_id': cls.category.id, 'uom_id': cls.units.id,
            'standard_price': 2.0})
        cls._put_in_stock(cls.cement, 100.0)
        cls._put_in_stock(cls.sand, 100.0)
        cls.env['construction.boq.material'].create({
            'boq_line_id': cls.item_block.id, 'product_id': cls.cement.id,
            'quantity': 60.0})

        company = cls.company
        users = dict(company_id=company.id, company_ids=[Command.set(company.ids)])
        cls.keeper = new_test_user(
            cls.env, 'cons_keeper', 'construction_store.group_site_storekeeper',
            construction_warehouse_ids=[Command.set(cls.warehouse.ids)], **users)
        cls.engineer = new_test_user(
            cls.env, 'cons_engineer', 'construction_project.group_project_engineer', **users)
        cls.clerk = new_test_user(cls.env, 'cons_clerk', 'base.group_user', **users)
        cls.other_engineer = new_test_user(
            cls.env, 'cons_other_engineer',
            'construction_project.group_project_engineer', **users)
        cls.boss = new_test_user(
            cls.env, 'cons_boss', 'construction_project.group_project_manager', **users)
        # The project's own engineer: its manager.
        cls.project.user_id = cls.engineer
        cls.stock_engineer = new_test_user(
            cls.env, 'cons_stock_engineer',
            'stock.group_stock_user,construction_project.group_project_engineer', **users)
        cls.keeper_engineer = new_test_user(
            cls.env, 'cons_keeper_engineer',
            'construction_store.group_site_storekeeper,construction_project.group_project_engineer',
            construction_warehouse_ids=[Command.set(cls.warehouse.ids)], **users)

        # Another site store of the same company, with a receipt and a
        # consumption of its own.
        cls.warehouse_b = cls.env['stock.warehouse'].create({
            'name': "Marina Store", 'code': 'MRNA', 'company_id': company.id})
        cls.consumption_type_b = cls.env['stock.picking.type'].create({
            'name': "Consumption", 'code': 'outgoing', 'sequence_code': 'CONSB',
            'warehouse_id': cls.warehouse_b.id, 'company_id': company.id,
            'default_location_src_id': cls.warehouse_b.lot_stock_id.id,
            'default_location_dest_id': cls.site_location.id,
            'analytic_costs': True})
        cls.receipt = cls._receipt_into(cls.warehouse)
        cls.receipt_b = cls._receipt_into(cls.warehouse_b)
        cls.consumption_b = cls.env['stock.picking'].create({
            'picking_type_id': cls.consumption_type_b.id,
            'location_id': cls.warehouse_b.lot_stock_id.id,
            'location_dest_id': cls.site_location.id,
            'project_id': cls.other_project.id,
            'move_ids': [Command.create({
                'product_id': cls.sand.id, 'product_uom_qty': 1.0,
                'location_id': cls.warehouse_b.lot_stock_id.id,
                'location_dest_id': cls.site_location.id,
            })],
        })

    @classmethod
    def _receipt_into(cls, warehouse):
        supplier = cls.env.ref('stock.stock_location_suppliers')
        return cls.env['stock.picking'].create({
            'picking_type_id': warehouse.in_type_id.id,
            'location_id': supplier.id,
            'location_dest_id': warehouse.lot_stock_id.id,
            'move_ids': [Command.create({
                'product_id': cls.cement.id, 'product_uom_qty': 3.0,
                'location_id': supplier.id,
                'location_dest_id': warehouse.lot_stock_id.id,
            })],
        })

    def _requested(self, quantity=4.0):
        """A cement consumption the storekeeper validated once."""
        picking = self._consumption(quantity=quantity, item=self.item_block)
        action = picking.with_user(self.keeper).button_validate()
        self.assertEqual(action['tag'], 'display_notification')
        return picking

    # --- what needs the engineer -------------------------------------------------

    def test_material_not_on_the_bill_is_free(self):
        picking = self._consumption(quantity=3.0, product=self.sand)
        self.assertFalse(picking.construction_engineer_approval_needed)
        self.assertIs(picking.with_user(self.keeper).button_validate(), True)
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.move_ids.construction_boq_line_id)
        self.assertFalse(picking.construction_engineer_requested_date)
        self.assertFalse(picking.construction_engineer_approval)

    def test_material_on_the_bill_needs_its_item(self):
        picking = self._consumption(quantity=3.0)
        with self.assertRaises(UserError):
            picking.with_user(self.keeper).button_validate()
        self.assertNotEqual(picking.state, 'done')

    # --- the flow -----------------------------------------------------------------

    def test_validate_sends_to_the_engineers_then_approve_then_validate(self):
        picking = self._consumption(quantity=4.0, item=self.item_block)
        self.assertTrue(picking.construction_engineer_approval_needed)
        action = picking.with_user(self.keeper).button_validate()
        self.assertEqual(action['type'], 'ir.actions.client')
        self.assertEqual(action['tag'], 'display_notification')
        self.assertIn(picking.name, action['params']['message'])
        self.assertNotEqual(picking.state, 'done')
        self.assertTrue(picking.construction_engineer_requested_date)
        self.assertEqual(picking.construction_engineer_approval, 'requested')
        requested_on = picking.construction_engineer_requested_date

        # Validating again before the approval sends it again, keeps the date.
        picking.with_user(self.keeper).button_validate()
        self.assertEqual(picking.construction_engineer_requested_date, requested_on)
        self.assertNotEqual(picking.state, 'done')

        # It is on the engineers' list, and only there until approved.
        action = self.env.ref('construction_store.action_construction_consumption_to_approve')
        domain = safe_eval(action.domain)
        Picking = self.env['stock.picking'].with_user(self.engineer)
        self.assertIn(picking, Picking.search(domain))

        messages = len(picking.message_ids)
        picking.with_user(self.engineer).action_construction_engineer_approve()
        self.assertEqual(picking.construction_engineer_approved_by_id, self.engineer)
        self.assertTrue(picking.construction_engineer_approved_date)
        self.assertEqual(picking.construction_engineer_approval, 'approved')
        self.assertEqual(len(picking.message_ids), messages)
        self.assertNotIn(picking, Picking.search(domain))

        picking.with_user(self.keeper).button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.construction_engineer_approved_by_id, self.engineer)
        self.assertEqual(picking.move_ids.construction_boq_line_id, self.item_block)

    def test_a_changed_line_takes_the_approval_back(self):
        picking = self._requested()
        picking.with_user(self.engineer).action_construction_engineer_approve()
        move = picking.move_ids.with_user(self.keeper)

        # Writing what is already there changes nothing, nor does reserving.
        move.write({'product_uom_qty': 4.0, 'construction_boq_line_id': self.item_block.id})
        picking.with_user(self.keeper).do_unreserve()
        picking.with_user(self.keeper).action_assign()
        self.assertEqual(picking.move_ids.quantity, 4.0)
        self.assertTrue(picking.construction_engineer_approved_date)

        move.quantity = 6.0
        self.assertFalse(picking.construction_engineer_approved_date)
        self.assertFalse(picking.construction_engineer_approved_by_id)
        self.assertEqual(picking.construction_engineer_approval, 'requested')
        action = picking.with_user(self.keeper).button_validate()
        self.assertEqual(action['tag'], 'display_notification')
        self.assertNotEqual(picking.state, 'done')

        # A line added to an approved transfer does the same.
        picking.with_user(self.engineer).action_construction_engineer_approve()
        picking.with_user(self.keeper).write({'move_ids': [Command.create({
            'product_id': self.sand.id, 'product_uom_qty': 1.0,
            'location_id': self.stock_location.id,
            'location_dest_id': self.site_location.id,
        })]})
        self.assertFalse(picking.construction_engineer_approved_date)

        picking.with_user(self.keeper).action_assign()
        picking.with_user(self.engineer).action_construction_engineer_approve()
        picking.with_user(self.keeper).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_validation_keeps_the_approval_of_a_partial_issue(self):
        """Issuing part of it and keeping the rest for later splits the line:
        the approval stays on what was issued, the backorder asks again."""
        picking = self._requested(quantity=10.0)
        picking.with_user(self.engineer).action_construction_engineer_approve()
        picking.move_ids.with_user(self.keeper).quantity = 6.0
        picking.with_user(self.engineer).action_construction_engineer_approve()
        action = picking.with_user(self.keeper).button_validate()
        self.assertEqual(action['res_model'], 'stock.backorder.confirmation')
        wizard = Form.from_action(self.env, action).save()
        wizard.process()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.construction_engineer_approved_by_id, self.engineer)
        backorder = picking.backorder_ids
        self.assertTrue(backorder)
        self.assertFalse(backorder.construction_engineer_approved_date)
        self.assertFalse(backorder.construction_engineer_requested_date)
        self.assertTrue(backorder.construction_engineer_approval_needed)

    def test_no_other_path_skips_the_approval(self):
        picking = self._consumption(quantity=4.0, item=self.item_block)
        with self.assertRaises(UserError):
            picking.move_ids._action_done()
        with self.assertRaises(UserError):
            picking._action_done()
        self.assertNotEqual(picking.state, 'done')

    # --- who may approve, and set the approval -------------------------------------

    def test_only_an_engineer_approves(self):
        picking = self._requested()
        with self.assertRaises(AccessError):
            picking.with_user(self.clerk).action_construction_engineer_approve()
        with self.assertRaises(AccessError):
            picking.with_user(self.keeper).action_construction_engineer_approve()
        self.assertFalse(picking.construction_engineer_approved_date)

    def test_only_the_projects_engineer_manager_or_a_manager_approves(self):
        picking = self._requested()
        # Another project's engineer is refused, and told who may approve.
        with self.assertRaises(AccessError) as caught:
            picking.with_user(self.other_engineer).action_construction_engineer_approve()
        self.assertIn(self.engineer.name, str(caught.exception))
        self.assertFalse(picking.construction_engineer_approved_date)
        # His list does not show it either; the project's engineer's does.
        action = self.env.ref('construction_store.action_construction_consumption_to_approve')
        domain = safe_eval(action.domain)
        self.assertNotIn(picking, self.env['stock.picking'].with_user(
            self.other_engineer).search(domain))
        self.assertIn(picking, self.env['stock.picking'].with_user(
            self.engineer).search(domain))
        self.assertIn(picking, self.env['stock.picking'].with_user(
            self.boss).search(domain))
        self.assertFalse(picking.with_user(self.other_engineer).construction_can_approve)
        self.assertTrue(picking.with_user(self.engineer).construction_can_approve)
        # A manager-group user approves any project's consumption.
        picking.with_user(self.boss).action_construction_engineer_approve()
        self.assertEqual(picking.construction_engineer_approved_by_id, self.boss)

    def test_the_project_manager_who_is_not_the_reviewer_approves(self):
        picking = self._requested()
        self.project.user_id = self.other_engineer
        picking.with_user(self.other_engineer).action_construction_engineer_approve()
        self.assertEqual(picking.construction_engineer_approved_by_id, self.other_engineer)
        with self.assertRaises(AccessError):
            self._requested().with_user(self.engineer).action_construction_engineer_approve()

    def test_the_approval_is_not_written_by_hand(self):
        picking = self._requested()
        with self.assertRaises(AccessError):
            picking.with_user(self.keeper).write({
                'construction_engineer_approved_by_id': self.keeper.id,
                'construction_engineer_approved_date': '2026-11-26 08:00:00'})
        with self.assertRaises(AccessError):
            self.env['stock.picking'].with_user(self.keeper).create({
                'picking_type_id': self.consumption_type.id,
                'construction_engineer_approved_date': '2026-11-26 08:00:00'})
        self.assertFalse(picking.construction_engineer_approved_date)

    def test_nothing_to_approve(self):
        picking = self._consumption(quantity=2.0, product=self.sand)
        with self.assertRaises(UserError):
            picking.with_user(self.engineer).action_construction_engineer_approve()

    # --- what an engineer reads --------------------------------------------------

    def test_engineer_reads_consumptions_only(self):
        picking = self._requested()
        as_engineer = picking.with_user(self.engineer)
        self.assertEqual(as_engineer.read(['name'])[0]['name'], picking.name)
        self.assertEqual(as_engineer.move_ids.product_id, self.cement)
        self.assertTrue(as_engineer.move_line_ids)
        # The form he approves from opens for him.
        form = Form(as_engineer)
        self.assertEqual(form.name, picking.name)
        # Receipts are not his to read.
        with self.assertRaises(AccessError):
            self.receipt.with_user(self.engineer).read(['name'])
        Picking = self.env['stock.picking'].with_user(self.engineer)
        found = Picking.search([('id', 'in', (picking | self.receipt).ids)])
        self.assertEqual(found, picking)
        self.assertFalse(self.env['stock.move'].with_user(self.engineer).search(
            [('picking_id', '=', self.receipt.id)]))
        # Nor does he change or validate a consumption.
        with self.assertRaises(AccessError):
            as_engineer.write({'origin': "changed"})
        with self.assertRaises(AccessError):
            as_engineer.button_validate()
        self.assertNotEqual(picking.state, 'done')

    def test_engineer_opens_consumption_with_lots_on(self):
        # With Lots & Serial Numbers on, the transfer form reads the lots of its
        # moves: the engineer reads them too, or the form he approves from does
        # not open for him.
        self.engineer.group_ids |= self.env.ref('stock.group_production_lot')
        picking = self._requested()
        form = Form(picking.with_user(self.engineer))
        self.assertEqual(form.name, picking.name)
        # Reading is all he gets on lots.
        with self.assertRaises(AccessError):
            self.env['stock.lot'].with_user(self.engineer).create(
                {'name': 'LOT-ENGINEER', 'product_id': self.cement.id})

    def test_inventory_user_engineer_still_reads_receipts(self):
        Picking = self.env['stock.picking'].with_user(self.stock_engineer)
        self.assertEqual(
            Picking.search([('id', 'in', (self.receipt | self.receipt_b).ids)]),
            self.receipt | self.receipt_b)
        self.receipt.with_user(self.stock_engineer).read(['name'])

    def test_storekeeper_engineer_keeps_his_stores(self):
        user = self.keeper_engineer
        # His own receipt, and another store's consumption (read only) ...
        self.receipt.with_user(user).read(['name'])
        self.consumption_b.with_user(user).read(['name'])
        with self.assertRaises(AccessError):
            self.consumption_b.with_user(user).write({'origin': "changed"})
        # ... but not another store's receipt.
        with self.assertRaises(AccessError):
            self.receipt_b.with_user(user).read(['name'])
        self.assertFalse(self.env['stock.picking'].with_user(user).search(
            [('id', '=', self.receipt_b.id)]))
