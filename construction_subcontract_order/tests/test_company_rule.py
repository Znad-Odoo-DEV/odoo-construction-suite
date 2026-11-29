# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOrderCompanyRule(TransactionCase):

    def test_orders_are_held_to_the_users_companies(self):
        rule = self.env.ref(
            'construction_subcontract_order.rule_construction_subcontract_order_company')
        self.assertEqual(rule.model_id.model, 'construction.subcontract.order')
        self.assertTrue(rule['global'])
        self.assertIn('company_ids', rule.domain_force)
