# -*- coding: utf-8 -*-
from lxml import etree

from odoo import Command
from odoo.tests import TransactionCase, tagged


def approve_certificate(request):
    """Walk a submitted certificate to Approved through the real actions."""
    groups = request.env['res.groups']
    for xmlid in ('group_request_pe_review', 'group_request_hr_review',
                  'group_request_approver'):
        groups |= request.env.ref('construction_requests.' + xmlid)
    request.env.user.write({'group_ids': [Command.link(g.id) for g in groups]})
    while request.state != 'approved':
        if request.state == 'pe_review':
            request.action_pe_review()
        elif request.state == 'hr_review':
            request.action_hr_review()
        else:
            request.action_approve()
    return request


@tagged('post_install', '-at_install', 'construction_subcontract_certified')
class TestContractCertified(TransactionCase):
    """What a contract shows as certified is its approved certificates'
    payable before deductions, without the one drawing the advance."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Certified Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Certified Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, contract_type='unit_price', **extra):
        contract = self.env['construction.subcontract'].create(dict({
            'description': "SC004 like",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Works", 'quantity': 1.0, 'unit_price': 700000.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 1.0,
                    'unit_price': 700000.0})],
            })],
        }, **extra))
        contract.action_approve()
        return contract

    def _certificate(self, contract, amount, advance=False, approve=True):
        item = contract.item_ids
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': amount,
                'is_advance_payment': advance,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': 1.0})],
            })],
        })
        request.action_submit()
        return approve_certificate(request) if approve else request

    def test_sc004_like_figures(self):
        contract = self._contract(on_progressive=True, progressive_percent=0.65)
        self._certificate(contract, 100000.0)
        self._certificate(contract, 187000.0)
        # left out: the advance, a submitted one and a draft
        self._certificate(contract, 210000.0, advance=True)
        self._certificate(contract, 50000.0, approve=False)
        draft = self.env['construction.request'].create({
            'request_type_id': self.spc.id, 'project_id': self.project.id,
            'contract_id': contract.id})
        self.assertEqual(draft.state, 'draft')
        expected = (100000.0 + 187000.0) / 0.65
        self.assertAlmostEqual(contract.amount_certified, expected, 2)
        self.assertAlmostEqual(
            contract.amount_remaining, 700000.0 - expected, 2)
        self.assertAlmostEqual(
            contract.percent_certified, 100.0 * expected / 700000.0, 4)
        self.assertTrue(60.0 < contract.percent_certified < 65.0)

    def test_not_paid_on_progress_counts_the_gross(self):
        contract = self._contract()
        self._certificate(contract, 70000.0)
        self.assertAlmostEqual(contract.amount_certified, 70000.0, 2)
        self.assertAlmostEqual(contract.percent_certified, 10.0, 4)

    def test_recomputes_when_a_certificate_is_approved(self):
        contract = self._contract()
        request = self._certificate(contract, 70000.0, approve=False)
        self.assertEqual(contract.amount_certified, 0.0)
        approve_certificate(request)
        self.assertAlmostEqual(contract.amount_certified, 70000.0, 2)

    def test_rate_only_has_no_percentage(self):
        contract = self._contract('rate_only')
        self._certificate(contract, 25.0)
        self.assertEqual(contract.percent_certified, 0.0)
        self.assertEqual(contract.amount_remaining, 0.0)
        self.assertEqual(contract.amount_certified, 25.0)

    def test_several_contracts_at_once(self):
        first = self._contract()
        second = self._contract()
        self._certificate(first, 7000.0)
        self._certificate(second, 14000.0)
        both = first | second
        both.invalidate_recordset()
        self.assertEqual(
            [round(c.amount_certified, 2) for c in both], [7000.0, 14000.0])

    def test_the_views_do_not_multiply_by_one_hundred(self):
        # the value is a percentage (63.29), so no percentage widget on it
        for view_type in ('form', 'list'):
            arch = self.env['construction.subcontract'].get_view(
                view_type=view_type)['arch']
            nodes = etree.fromstring(arch).xpath(
                "//field[@name='percent_certified']")
            self.assertTrue(nodes, view_type)
            for node in nodes:
                self.assertNotEqual(node.get('widget'), 'percentage')
