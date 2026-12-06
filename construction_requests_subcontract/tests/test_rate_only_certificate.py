# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate

NO_LIMIT = 10000000000


@tagged('post_install', '-at_install', 'construction_subcontract_rate_only')
class TestRateOnlyCertificate(TransactionCase):
    """A site payment certificate claims against a sector; on a rate only
    contract the sector quantity is no limit."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Certificate Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Certificate Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, contract_type, quantity, sector_quantity):
        contract = self.env['construction.subcontract'].create({
            'description': "Certificate test %s" % contract_type,
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Conduit", 'quantity': quantity, 'unit_price': 25.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': sector_quantity,
                    'unit_price': 25.0})],
            })],
        })
        contract.action_approve()
        return contract

    def _certificate(self, contract, claimed):
        item = contract.item_ids
        return self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': item.unit_price,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': claimed})],
            })],
        })

    def _claim(self, certificate):
        return certificate.certificate_line_ids.claim_ids

    def test_rate_only_claim_is_never_over_claimed(self):
        contract = self._contract('rate_only', 0.0, 0.0)
        first = self._certificate(contract, 120.0)
        first.action_submit()
        second = self._certificate(contract, 300.0)
        claim = self._claim(second)
        self.assertEqual(claim.quantity_certified_before, 120.0)
        self.assertFalse(claim.over_claimed)
        # what was claimed is paid at the rate, with no total to run past
        self.assertEqual(second.certificate_line_ids.amount, 300.0 * 25.0)
        sector = contract.item_ids.sector_ids
        self.assertEqual(sector.quantity_certified, 120.0)
        self.assertEqual(sector.quantity_remaining, 0.0)
        # only an approved certificate counts as certified
        self.assertEqual(contract.amount_certified, 0.0)
        approve_certificate(first)
        self.assertEqual(contract.amount_certified, 120.0 * 25.0)
        self.assertEqual(contract.amount_remaining, 0.0)

    def test_rate_only_with_the_old_no_limit_value(self):
        contract = self._contract('rate_only', 0.0, NO_LIMIT)
        claim = self._claim(self._certificate(contract, 50.0))
        self.assertFalse(claim.over_claimed)

    def test_unit_price_claim_beyond_the_sector_is_still_flagged(self):
        contract = self._contract('unit_price', 100.0, 100.0)
        first = self._certificate(contract, 80.0)
        first.action_submit()
        second = self._certificate(contract, 30.0)
        self.assertTrue(self._claim(second).over_claimed)
        within = self._certificate(contract, 20.0)
        self.assertFalse(self._claim(within).over_claimed)

    def test_unit_price_with_no_quantity_is_still_flagged(self):
        contract = self._contract('unit_price', 0.0, 0.0)
        claim = self._claim(self._certificate(contract, 1.0))
        self.assertTrue(claim.over_claimed)

    def test_lump_sum_claim_beyond_the_sector_is_still_flagged(self):
        contract = self._contract('lump_sum', 1.0, 1.0)
        claim = self._claim(self._certificate(contract, 2.0))
        self.assertTrue(claim.over_claimed)
