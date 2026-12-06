# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBoqApprovalRate(TransactionCase):
    """A bill is not approved while an item has a quantity and no rate, unless
    the item says its rate is included elsewhere."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.project = cls.env['project.project'].create({
            'name': "Cedar Tower", 'is_construction': True,
            'company_id': cls.company.id})

    def _boq(self, *items):
        return self.env['construction.boq'].create({
            'project_id': self.project.id,
            'company_id': self.company.id,
            'currency_id': self.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Block Works", 'code': '3',
                'line_ids': [Command.create(vals) for vals in items],
            })],
        })

    def test_an_item_with_a_quantity_and_no_rate_blocks_approval(self):
        boq = self._boq(
            {'name': "Blockwork 200 mm", 'code': '3.01',
             'quantity': 900.0, 'unit_price': 60.0},
            {'name': "Lintel to openings", 'code': '3.02',
             'quantity': 12.0, 'unit_price': 0.0})
        with self.assertRaises(UserError) as caught:
            boq.action_approve()
        self.assertIn("3.02 - Lintel to openings", str(caught.exception))
        self.assertNotIn("3.01", str(caught.exception))
        self.assertEqual(boq.state, 'draft')

    def test_a_rate_included_elsewhere_lets_it_through(self):
        boq = self._boq(
            {'name': "Blockwork 200 mm", 'code': '3.01',
             'quantity': 900.0, 'unit_price': 60.0},
            {'name': "Lintel to openings", 'code': '3.02',
             'quantity': 12.0, 'unit_price': 0.0, 'rate_included': True})
        boq.action_approve()
        self.assertEqual(boq.state, 'approved')

    def test_an_item_with_no_quantity_does_not_block(self):
        boq = self._boq(
            {'name': "Blockwork 200 mm", 'code': '3.01',
             'quantity': 900.0, 'unit_price': 60.0},
            {'name': "Provisional sum", 'code': '3.03',
             'quantity': 0.0, 'unit_price': 0.0})
        boq.action_approve()
        self.assertEqual(boq.state, 'approved')

    def test_a_heading_does_not_block(self):
        boq = self._boq(
            {'name': "Blockwork 200 mm", 'code': '3.01',
             'quantity': 900.0, 'unit_price': 60.0},
            {'name': "Internal walls", 'display_type': 'line_section'})
        boq.action_approve()
        self.assertEqual(boq.state, 'approved')

    def test_only_ten_items_are_named(self):
        boq = self._boq(*[
            {'name': "Item %02d" % i, 'code': '9.%02d' % i, 'quantity': 1.0}
            for i in range(13)])
        with self.assertRaises(UserError) as caught:
            boq.action_approve()
        message = str(caught.exception)
        self.assertIn("9.09 - Item 09", message)
        self.assertNotIn("9.10 - Item 10", message)
        self.assertIn("and 3 more", message)
