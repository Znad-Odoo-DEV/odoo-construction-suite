# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOrderCompanyRule(TransactionCase):

    def test_orders_are_held_to_the_users_companies(self):
        rule = self.env.ref(
            'construction_subcontract_order.rule_construction_subcontract_order_company')
        self.assertEqual(rule.model_id.model, 'construction.subcontract.order')
        # Odoo 20: a global rule is an ir.access restriction with no group.
        self.assertFalse(rule.group_id)
        self.assertEqual(rule.kind, 'restriction')
        self.assertIn('company_ids', rule.domain)
