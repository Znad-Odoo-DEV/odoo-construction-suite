# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCertificateRules(TransactionCase):

    def test_certificate_lines_are_held_to_companies_and_own_requests(self):
        company = self.env.ref(
            'construction_requests_subcontract.rule_construction_request_certificate_line_company')
        self.assertTrue(company['global'])
        self.assertIn('company_ids', company.domain_force)
        claim = self.env.ref(
            'construction_requests_subcontract.rule_construction_request_certificate_claim_company')
        self.assertTrue(claim['global'])
        own = self.env.ref(
            'construction_requests_subcontract.rule_request_certificate_line_own')
        self.assertEqual(
            own.groups, self.env.ref('construction_requests.group_request_user'))
