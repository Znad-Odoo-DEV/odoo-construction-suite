# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCertificateRules(TransactionCase):

    def test_certificate_lines_are_held_to_companies_and_own_requests(self):
        company = self.env.ref(
            'construction_requests_subcontract.rule_construction_request_certificate_line_company')
        # Odoo 20: a global rule is an ir.access restriction with no group.
        self.assertFalse(company.group_id)
        self.assertEqual(company.kind, 'restriction')
        self.assertIn('company_ids', company.domain)
        claim = self.env.ref(
            'construction_requests_subcontract.rule_construction_request_certificate_claim_company')
        self.assertFalse(claim.group_id)
        self.assertEqual(claim.kind, 'restriction')
        own = self.env.ref(
            'construction_requests_subcontract.rule_request_certificate_line_own')
        # The requester's rule is now a restriction whose domain applies to
        # the members of group_request_user only (ir.access, Odoo 20).
        self.assertEqual(own.kind, 'restriction')
        self.assertIn("user.has_group('construction_requests.group_request_user')", own.domain)
        self.assertIn('requested_by_id', own.domain)
