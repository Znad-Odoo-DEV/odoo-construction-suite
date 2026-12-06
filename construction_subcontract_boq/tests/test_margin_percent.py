# -*- coding: utf-8 -*-
from lxml import etree

from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_boq')
class TestSubcontractMarginPercent(TransactionCase):
    """Margin % is a ratio (0.6615 = 66.15 %), as the percentage widget expects."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Sub Margin Tower"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Margin Subcontractor", 'is_company': True})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.env.company.id,
            'currency_id': cls.env.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Works", 'code': 'A',
                'line_ids': [
                    Command.create({'name': "Sold", 'code': 'A.1', 'quantity': 10.0,
                                    'unit_price': 65.0}),
                    Command.create({'name': "Free", 'code': 'A.2', 'quantity': 5.0,
                                    'unit_price': 0.0}),
                ],
            })],
        })
        cls.sold = cls.boq.line_ids.filtered(lambda l: l.code == 'A.1')
        cls.free = cls.boq.line_ids.filtered(lambda l: l.code == 'A.2')
        cls.contract = cls.env['construction.subcontract'].create({
            'description': "Margin test",
            'partner_id': cls.partner.id,
            'project_id': cls.project.id,
            'item_ids': [
                Command.create({'name': "Item 1", 'quantity': 10.0, 'unit_price': 22.0,
                                'boq_line_id': cls.sold.id}),
                Command.create({'name': "Item 2", 'quantity': 5.0, 'unit_price': 7.0,
                                'boq_line_id': cls.free.id}),
            ],
        })

    def test_item_margin_is_a_ratio(self):
        item = self.contract.item_ids[0]
        self.assertAlmostEqual(item.margin_percent, 43.0 / 65.0, places=6)

    def test_contract_margin_is_a_ratio(self):
        # only the item with a selling price counts: (65 - 22) * 10 / 650
        item2 = self.contract.item_ids[1]
        self.assertEqual(item2.margin_percent, 0.0)
        expected = (430.0 + item2.margin_amount) / 650.0
        self.assertAlmostEqual(self.contract.margin_percent, expected, places=6)

    def test_zero_selling_price_gives_zero(self):
        contract = self.env['construction.subcontract'].create({
            'description': "Zero sold",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'item_ids': [Command.create({
                'name': "Item", 'quantity': 1.0, 'unit_price': 5.0,
                'boq_line_id': self.free.id})],
        })
        self.assertEqual(contract.margin_percent, 0.0)
        self.assertEqual(contract.item_ids.margin_percent, 0.0)

    def test_views_show_margin_with_percentage_widget(self):
        for model, view_type in (('construction.subcontract', 'form'), ('construction.subcontract', 'list'),
                                 ('construction.subcontract.item', 'list'),
                                 ('construction.subcontract.item', 'form')):
            arch = self.env[model].get_view(view_type=view_type)['arch']
            for node in etree.fromstring(arch).xpath("//field[@name='margin_percent']"):
                self.assertEqual(node.get('widget'), 'percentage', (model, view_type))
