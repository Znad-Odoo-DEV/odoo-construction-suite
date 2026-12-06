# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate


@tagged('post_install', '-at_install', 'construction_subcontract_retention_release')
class TestRetentionRelease(TransactionCase):
    """Retention released is money handed over, not work done: it stays out
    of the work and everything worked out from it, and is added to the sub
    total."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Release Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Release Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, **extra):
        contract = self.env['construction.subcontract'].create(dict({
            'description': "Retention released",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': 'unit_price',
            'has_retention': True, 'retention_percent': 10.0,
            'has_advance': True, 'advance_recovery_percent': 20.0,
            'advance_amount': 100000.0,
            'vat_applicable': True, 'vat_percent': 5.0,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Works", 'quantity': 10.0, 'unit_price': 1000.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 10.0,
                    'unit_price': 1000.0})],
            })],
        }, **extra))
        contract.action_approve()
        return contract

    def _certificate(self, contract, work=0.0, release=0.0):
        item = contract.item_ids
        lines = []
        for amount, is_release in ((work, False), (release, True)):
            if amount:
                lines.append(Command.create({
                    'item_id': item.id, 'unit_price': amount,
                    'is_retention_release': is_release,
                    'claim_ids': [Command.create({
                        'sector_id': item.sector_ids.id, 'quantity': 1.0})],
                }))
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': lines,
        })
        request.action_submit()
        return request

    def test_release_is_added_to_the_sub_total(self):
        request = self._certificate(self._contract(), work=1000.0, release=500.0)
        self.assertAlmostEqual(request.certificate_gross, 1000.0, 2)
        self.assertAlmostEqual(request.certificate_payable, 1000.0, 2)
        self.assertAlmostEqual(request.certificate_retention, 100.0, 2)
        self.assertAlmostEqual(request.certificate_advance_recovery, 200.0, 2)
        self.assertAlmostEqual(request.certificate_retention_release, 500.0, 2)
        self.assertAlmostEqual(request.certificate_subtotal, 1200.0, 2)
        self.assertAlmostEqual(request.certificate_vat, 60.0, 2)
        self.assertAlmostEqual(request.certificate_net, 1260.0, 2)

    def test_release_is_not_grossed_up(self):
        contract = self._contract(on_progressive=True, progressive_percent=0.5)
        request = self._certificate(contract, work=1000.0, release=500.0)
        self.assertAlmostEqual(request.certificate_payable, 2000.0, 2)
        self.assertAlmostEqual(request.certificate_retention, 100.0, 2)
        self.assertAlmostEqual(request.certificate_advance_recovery, 400.0, 2)
        self.assertAlmostEqual(request.certificate_subtotal, 2000.0, 2)
        self.assertAlmostEqual(request.certificate_net, 2100.0, 2)

    def test_release_alone(self):
        request = self._certificate(self._contract(), release=500.0)
        self.assertEqual(request.certificate_gross, 0.0)
        self.assertEqual(request.certificate_retention, 0.0)
        self.assertEqual(request.certificate_advance_recovery, 0.0)
        self.assertAlmostEqual(request.certificate_subtotal, 500.0, 2)
        self.assertAlmostEqual(request.certificate_net, 525.0, 2)

    def test_release_certifies_no_work(self):
        contract = self._contract()
        # 600 held on an earlier certificate, for this one to release
        approve_certificate(self._certificate(contract, work=6000.0))
        request = self._certificate(contract, work=1000.0, release=500.0)
        sector = contract.item_ids.sector_ids
        self.assertAlmostEqual(sector.quantity_certified, 2.0, 3)
        release = request.certificate_line_ids.filtered('is_retention_release')
        self.assertEqual(release.claim_ids.quantity_billed, 0.0)
        approve_certificate(request)
        self.assertAlmostEqual(contract.amount_certified, 7000.0, 2)

    def _to_approve(self, request):
        """Walk a submitted certificate up to its approval, not through it."""
        groups = self.env['res.groups']
        for xmlid in ('group_request_pe_review', 'group_request_hr_review',
                      'group_request_approver'):
            groups |= self.env.ref('construction_requests.' + xmlid)
        self.env.user.write({'group_ids': [Command.link(g.id) for g in groups]})
        while request.state != 'to_approve':
            if request.state == 'pe_review':
                request.action_pe_review()
            else:
                request.action_hr_review()
        return request

    def test_release_cannot_pass_the_retention_held(self):
        contract = self._contract()
        approve_certificate(self._certificate(contract, work=3000.0))
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.retention_held, 300.0, 2)
        self.assertEqual(contract.retention_released, 0.0)
        self.assertAlmostEqual(contract.retention_balance, 300.0, 2)
        # 500 typed where 300 is held: the bill would debit the retention
        # account 200 past nothing
        too_much = self._to_approve(self._certificate(contract, release=500.0))
        with self.assertRaises(UserError) as caught:
            too_much.action_approve()
        self.assertIn("left to release", str(caught.exception))
        self.assertEqual(too_much.state, 'to_approve')
        fits = self._to_approve(self._certificate(contract, release=300.0))
        fits.action_approve()
        self.assertEqual(fits.state, 'approved')
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.retention_released, 300.0, 2)
        self.assertAlmostEqual(contract.retention_balance, 0.0, 2)
        more = self._to_approve(self._certificate(contract, release=1.0))
        with self.assertRaises(UserError):
            more.action_approve()

    def test_nothing_held_nothing_released(self):
        contract = self._contract()
        request = self._to_approve(self._certificate(contract, release=500.0))
        with self.assertRaises(UserError):
            request.action_approve()
        self.assertEqual(request.state, 'to_approve')

    def test_releases_approved_together_count_against_each_other(self):
        contract = self._contract()
        approve_certificate(self._certificate(contract, work=3000.0))
        first = self._to_approve(self._certificate(contract, release=200.0))
        second = self._to_approve(self._certificate(contract, release=200.0))
        with self.assertRaises(UserError):
            (first | second).action_approve()
        self.assertEqual((first | second).mapped('state'),
                         ['to_approve', 'to_approve'])

    def test_a_line_is_advance_or_release_not_both(self):
        request = self._certificate(self._contract(), work=1000.0)
        with self.assertRaises(ValidationError):
            request.certificate_line_ids.write(
                {'is_advance_payment': True, 'is_retention_release': True})
