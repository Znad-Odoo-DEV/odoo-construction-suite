# -*- coding: utf-8 -*-
"""A consumption names the BOQ item it was used for, through Validate: it has
to when the material is listed on the project's approved bill."""
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestBoqConsumption(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._put_in_stock(cls.cement, 100.0)

    def _list_on_bill(self, item, product=None):
        self.env['construction.boq.material'].create({
            'boq_line_id': item.id, 'product_id': (product or self.cement).id,
            'quantity': 50.0})

    def test_consumption_without_item_is_refused(self):
        self._list_on_bill(self.item_block)
        picking = self._consumption(quantity=4.0)
        with self.assertRaises(UserError) as caught:
            picking.button_validate()
        message = str(caught.exception)
        self.assertIn(self.cement.display_name, message)
        self.assertIn(self.project.display_name, message)
        self.assertNotEqual(picking.state, 'done')
        # Not only the button: a move done any other way is held too.
        with self.assertRaises(UserError):
            picking.move_ids._action_done()

    def test_material_not_on_the_bill_needs_no_item(self):
        picking = self._consumption(quantity=4.0)
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.move_ids.construction_boq_line_id)

    def test_consumption_with_item_is_done_and_valued(self):
        picking = self._consumption(quantity=4.0, item=self.item_block)
        self.assertTrue(picking.construction_boq_applies)
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        move = picking.move_ids
        self.assertEqual(move.construction_boq_line_id, self.item_block)
        # Odoo 20 signs the value: an issue (outgoing) is negative.
        self.assertAlmostEqual(move.value, -20.0, 2)

    def test_project_without_approved_bill_is_free(self):
        self.assertEqual(self.other_boq.state, 'draft')
        picking = self._consumption(quantity=2.0, project=self.other_project)
        picking.button_validate()
        self.assertEqual(picking.state, 'done')

    def test_item_of_another_project_is_refused(self):
        picking = self._consumption(quantity=1.0)
        with self.assertRaises(ValidationError):
            picking.move_ids.construction_boq_line_id = self.other_item

    def test_return_keeps_the_item(self):
        picking = self._consumption(quantity=4.0, item=self.item_block)
        picking.button_validate()
        returned = self._return(picking, 1.0)
        self.assertEqual(returned.move_ids.construction_boq_line_id, self.item_block)
        self.assertEqual(returned.move_ids.origin_returned_move_id, picking.move_ids)
        returned.button_validate()
        self.assertEqual(returned.state, 'done')

    def test_return_into_stock_is_exempt(self):
        # Issued before the bill was approved, so without an item ...
        self._list_on_bill(self.other_item)
        picking = self._consumption(quantity=3.0, project=self.other_project)
        picking.button_validate()
        self.other_boq.action_approve()
        # ... the return still goes back to the store without one.
        returned = self._return(picking, 1.0)
        self.assertFalse(returned.move_ids.construction_boq_line_id)
        returned.button_validate()
        self.assertEqual(returned.state, 'done')
        # A new issue on that project now needs one.
        with self.assertRaises(UserError):
            self._consumption(quantity=1.0, project=self.other_project).button_validate()

    def test_not_a_consumption_is_free(self):
        """A delivery to a customer is not charged to the bill."""
        out_type = self.warehouse.out_type_id
        picking = self.env['stock.picking'].create({
            'picking_type_id': out_type.id,
            'location_id': self.stock_location.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            'project_id': self.project.id,
            'move_ids': [(0, 0, {
                'product_id': self.cement.id, 'product_uom_qty': 1.0,
                'uom_id': self.units.id,
                'location_id': self.stock_location.id,
                'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            })],
        })
        self.assertFalse(picking.construction_boq_applies)
        picking.action_confirm()
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
