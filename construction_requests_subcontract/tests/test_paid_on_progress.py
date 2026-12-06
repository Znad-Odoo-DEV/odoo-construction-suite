# -*- coding: utf-8 -*-

from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_paid_on_progress')
class TestPaidOnProgress(TransactionCase):
    """A contract paid on progress pays a share of the work, and the advance
    recovery and the subtotal start from the work grossed up by that share."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Progress Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Progress Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, **extra):
        contract = self.env['construction.subcontract'].create(dict({
            'description': "Paid on progress",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': 'unit_price',
            'has_retention': True, 'retention_percent': 10.0,
            'has_advance': True, 'advance_recovery_percent': 30.0,
            # paid outside the certificates: nothing caps what they recover
            'advance_amount': 1000000.0,
            'vat_applicable': True, 'vat_percent': 5.0,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Works", 'quantity': 1.0, 'unit_price': 100000.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 1.0,
                    'unit_price': 100000.0})],
            })],
        }, **extra))
        contract.action_approve()
        return contract

    def _certificate(self, contract, amount, advance=False, percent=100.0,
                     **extra):
        item = contract.item_ids
        request = self.env['construction.request'].create(dict({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': amount,
                'is_advance_payment': advance, 'billed_percent': percent,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': 1.0})],
            })],
        }, **extra))
        request.action_submit()
        return request

    def test_example_one(self):
        request = self._certificate(
            self._contract(on_progressive=True, progressive_percent=0.7),
            18800.0)
        self.assertAlmostEqual(request.certificate_gross, 18800.0, 2)
        self.assertAlmostEqual(request.certificate_payable, 26857.142857, 2)
        self.assertAlmostEqual(request.certificate_retention, 1880.0, 2)
        self.assertAlmostEqual(request.certificate_advance_recovery, 8057.142857, 2)
        self.assertAlmostEqual(request.certificate_subtotal, 16920.0, 2)
        self.assertAlmostEqual(request.certificate_vat, 846.0, 2)
        self.assertAlmostEqual(request.certificate_net, 17766.0, 2)

    def test_example_two_with_penalty(self):
        contract = self._contract(
            on_progressive=True, progressive_percent=0.65,
            retention_percent=5.0)
        request = self._certificate(
            contract, 75994.84, has_penalty=True,
            certificate_penalty=39128.12)
        self.assertAlmostEqual(request.certificate_payable, 116915.138462, 2)
        self.assertAlmostEqual(request.certificate_retention, 3799.742, 2)
        self.assertAlmostEqual(request.certificate_advance_recovery, 35074.541538, 2)
        self.assertAlmostEqual(request.certificate_subtotal, 38912.734923, 2)
        self.assertAlmostEqual(request.certificate_vat, 1945.636746, 2)
        self.assertAlmostEqual(request.certificate_net, 40858.371669, 2)

    def test_contract_not_on_progress_keeps_the_old_figures(self):
        # a share on the contract means nothing unless it is paid on progress
        request = self._certificate(
            self._contract(on_progressive=False, progressive_percent=0.7),
            18800.0)
        self.assertAlmostEqual(request.certificate_payable, 18800.0, 2)
        self.assertAlmostEqual(request.certificate_advance_recovery, 5640.0, 2)
        self.assertAlmostEqual(request.certificate_subtotal, 11280.0, 2)
        self.assertAlmostEqual(request.certificate_net, 11844.0, 2)

    def test_share_of_one_or_zero_is_no_reduction(self):
        for share in (1.0, 0.0):
            request = self._certificate(
                self._contract(on_progressive=True, progressive_percent=share),
                18800.0)
            self.assertAlmostEqual(request.certificate_payable, 18800.0, 2)
            self.assertAlmostEqual(request.certificate_net, 11844.0, 2)

    def test_drawing_the_advance_has_no_retention_or_recovery(self):
        request = self._certificate(
            self._contract(on_progressive=True, progressive_percent=0.7),
            18800.0, advance=True)
        self.assertEqual(request.certificate_retention, 0.0)
        self.assertEqual(request.certificate_advance_recovery, 0.0)

    def test_drawing_the_advance_is_not_grossed_up(self):
        contract = self._contract(
            on_progressive=True, progressive_percent=0.65,
            retention_percent=5.0)
        request = self._certificate(contract, 210000.0, advance=True)
        self.assertAlmostEqual(request.certificate_payable, 210000.0, 2)
        self.assertEqual(request.certificate_retention, 0.0)
        self.assertEqual(request.certificate_advance_recovery, 0.0)
        self.assertAlmostEqual(request.certificate_subtotal, 210000.0, 2)
        self.assertAlmostEqual(request.certificate_vat, 10500.0, 2)
        self.assertAlmostEqual(request.certificate_net, 220500.0, 2)

    def test_billed_percent_applies_to_the_work_done(self):
        request = self._certificate(
            self._contract(on_progressive=True, progressive_percent=0.7),
            18800.0, percent=50.0)
        self.assertAlmostEqual(request.certificate_gross, 9400.0, 2)
        self.assertAlmostEqual(request.certificate_payable, 9400.0 / 0.7, 2)
        self.assertAlmostEqual(request.certificate_retention, 940.0, 2)

    def test_changing_the_contract_share_recomputes(self):
        contract = self._contract(on_progressive=True, progressive_percent=0.7)
        request = self._certificate(contract, 18800.0)
        contract.progressive_percent = 0.5
        self.assertAlmostEqual(request.certificate_payable, 37600.0, 2)
