# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_billed_percent')
class TestBilledPercent(TransactionCase):
    """Progressive payment: a line is billed in shares, and the contract's
    progress counts the billed share, not the whole quantity each time."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Billed Percent Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Billed Percent Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, contract_type='unit_price', quantity=46.0, **extra):
        contract = self.env['construction.subcontract'].create(dict({
            'description': "Billed percent %s" % contract_type,
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Door", 'quantity': quantity, 'unit_price': 7080.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': quantity,
                    'unit_price': 7080.0})],
            })],
        }, **extra))
        contract.action_approve()
        return contract

    def _certificate(self, contract, claimed=46.0, percent=None):
        item = contract.item_ids
        line = {
            'item_id': item.id, 'unit_price': item.unit_price,
            'claim_ids': [Command.create({
                'sector_id': item.sector_ids.id, 'quantity': claimed})],
        }
        if percent is not None:
            line['billed_percent'] = percent
        return self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create(line)],
        })

    def test_default_bills_the_whole_line(self):
        line = self._certificate(self._contract()).certificate_line_ids
        self.assertEqual(line.billed_percent, 100.0)
        self.assertAlmostEqual(line.amount, 46 * 7080.0, 2)

    def test_amount_follows_the_percent(self):
        contract = self._contract()
        for percent in (11.0, 16.5):
            line = self._certificate(contract, percent=percent).certificate_line_ids
            self.assertAlmostEqual(line.amount, 46 * 7080.0 * percent / 100, 2)

    def test_percent_out_of_range_is_refused(self):
        contract = self._contract()
        for bad in (120.0, -1.0):
            with self.assertRaises(ValidationError):
                self._certificate(contract, percent=bad)
        # the edges are allowed
        self._certificate(contract, percent=0.0)
        self._certificate(contract, percent=100.0)

    def test_totals_of_a_certificate_with_mixed_percents(self):
        contract = self._contract(
            has_retention=True, retention_percent=10.0,
            has_advance=True, advance_recovery_percent=5.0,
            advance_amount=100000.0,
            vat_applicable=True, vat_percent=5.0)
        item = contract.item_ids
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [
                Command.create({
                    'item_id': item.id, 'unit_price': 1000.0,
                    'billed_percent': 50.0,
                    'claim_ids': [Command.create({
                        'sector_id': item.sector_ids.id, 'quantity': 10.0})]}),
                Command.create({
                    'item_id': item.id, 'unit_price': 200.0,
                    'billed_percent': 25.0,
                    'claim_ids': [Command.create({
                        'sector_id': item.sector_ids.id, 'quantity': 20.0})]}),
            ],
        })
        # 10 x 1000 x 50% + 20 x 200 x 25% = 5000 + 1000
        self.assertAlmostEqual(request.certificate_gross, 6000.0, 2)
        self.assertAlmostEqual(request.certificate_retention, 600.0, 2)
        self.assertAlmostEqual(request.certificate_advance_recovery, 300.0, 2)
        self.assertAlmostEqual(request.certificate_subtotal, 5100.0, 2)
        self.assertAlmostEqual(request.certificate_vat, 255.0, 2)
        self.assertAlmostEqual(request.certificate_net, 5355.0, 2)

    def test_progress_counts_the_billed_share(self):
        contract = self._contract()
        self._certificate(contract, 46.0, 11.0).action_submit()
        self._certificate(contract, 46.0, 16.5).action_submit()
        sector = contract.item_ids.sector_ids
        # 46 x 27.5%, not 92 doors
        self.assertAlmostEqual(sector.quantity_certified, 46 * 0.275, 4)
        # submitted is not approved: the contract's certified figure waits
        self.assertEqual(contract.amount_certified, 0.0)

    def test_over_claim_uses_the_billed_share(self):
        contract = self._contract()
        self._certificate(contract, 46.0, 60.0).action_submit()
        # 27.6 done; another 46 at 40% = 18.4 -> 46.0, exactly the sector
        fits = self._certificate(contract, 46.0, 40.0)
        self.assertFalse(fits.certificate_line_ids.claim_ids.over_claimed)
        # 46 at 41% = 18.86 -> 46.46 > 46
        over = self._certificate(contract, 46.0, 41.0)
        self.assertTrue(over.certificate_line_ids.claim_ids.over_claimed)

    def test_rate_only_is_never_over_claimed_at_any_percent(self):
        contract = self._contract('rate_only', 0.0)
        self._certificate(contract, 500.0, 100.0).action_submit()
        claim = self._certificate(
            contract, 900.0, 100.0).certificate_line_ids.claim_ids
        self.assertFalse(claim.over_claimed)
