# -*- coding: utf-8 -*-
from lxml import etree

from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestBoqMarginPercent(TransactionCase):
    """Margin % is a ratio (0.2615 = 26.15 %), as the percentage widget expects."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Margin Tower"})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.env.company.id,
            'currency_id': cls.env.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Works", 'code': 'A',
                'line_ids': [
                    Command.create({'name': "Sold", 'code': 'A.1', 'quantity': 10.0,
                                    'unit_price': 65.0, 'cost_unit': 48.0}),
                    Command.create({'name': "Free", 'code': 'A.2', 'quantity': 5.0,
                                    'unit_price': 0.0, 'cost_unit': 10.0}),
                ],
            })],
        })

    def test_line_margin_is_a_ratio(self):
        line = self.boq.line_ids.filtered(lambda l: l.code == 'A.1')
        self.assertAlmostEqual(line.margin_percent, 17.0 / 65.0, places=6)

    def test_boq_margin_is_a_ratio(self):
        # 650 sold; cost 10 x 48 + 5 x 10 = 530 (the free line still costs).
        self.assertAlmostEqual(self.boq.margin_percent, 120.0 / 650.0, places=6)

    def test_zero_selling_price_gives_zero(self):
        free = self.boq.line_ids.filtered(lambda l: l.code == 'A.2')
        self.assertEqual(free.margin_percent, 0.0)
        empty = self.env['construction.boq'].create({
            'project_id': self.project.id, 'revision': 99,
            'company_id': self.env.company.id,
            'currency_id': self.env.company.currency_id.id})
        self.assertEqual(empty.margin_percent, 0.0)

    def test_views_show_margin_with_percentage_widget(self):
        for model, view_type in (('construction.boq', 'form'), ('construction.boq', 'list'),
                                 ('construction.boq.line', 'form'), ('construction.boq.line', 'list')):
            arch = self.env[model].get_view(view_type=view_type)['arch']
            nodes = etree.fromstring(arch).xpath("//field[@name='margin_percent']")
            for node in nodes:
                self.assertEqual(node.get('widget'), 'percentage', (model, view_type))
