# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import ConstructionProgressCommon


@tagged('post_install', '-at_install')
class TestVariationMeasuredOnceApproved(ConstructionProgressCommon):
    """Owner's rule: a Variation item is measured only once its Variation
    Order is approved."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vo = cls.env['construction.request'].create({
            'request_type_id': cls.env.ref('construction_requests.request_type_vo').id,
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'description': "VO-01 extra tiling to the lobby",
            'amount': 4000.0,
        })
        cls.vo.action_submit()
        action = cls.boq.with_user(cls.manager).action_add_variation_items()
        cls.extra = cls.env['construction.boq.line'].with_user(cls.manager).with_context(
            action['context']).create({
                'name': "Porcelain tiling 600 x 600", 'code': 'VO1.01',
                'quantity': 40.0, 'unit_price': 100.0,
                'vo_request_id': cls.vo.id,
            })

    def test_fill_from_the_bill_leaves_out_a_pending_variation(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31), [])
        sheet.with_user(self.engineer).action_generate_lines()
        self.assertNotIn(self.extra, sheet.line_ids.boq_line_id)
        self.assertIn(self.tiles, sheet.line_ids.boq_line_id)

    def test_a_pending_variation_cannot_be_submitted(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31), [(self.extra, 5.0, False)])
        with self.assertRaisesRegex(UserError, 'not approved yet'):
            sheet.with_user(self.engineer).action_submit()
        self.assertEqual(sheet.state, 'draft')

    def test_a_pending_variation_at_nought_does_not_block(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.extra, 0.0, False), (self.tiles, 5.0, False)])
        sheet.with_user(self.engineer).action_submit()
        self.assertEqual(sheet.state, 'submitted')

    def test_an_approved_variation_is_measured(self):
        self.vo.write({'state': 'approved'})  # superuser: the request's own flow is tested in construction_requests
        sheet = self._sheet(self._d(1, 1), self._d(1, 31), [])
        sheet.with_user(self.engineer).action_generate_lines()
        self.assertIn(self.extra, sheet.line_ids.boq_line_id)
        sheet.line_ids.filtered(lambda l: l.boq_line_id == self.extra).quantity = 5.0
        sheet.with_user(self.engineer).action_submit()
        self.assertEqual(sheet.state, 'submitted')
