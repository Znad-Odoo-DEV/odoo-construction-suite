# -*- coding: utf-8 -*-
"""The dashboard's subcontract cost leaves the advance drawings out.

As the cost report and the contract's certified figure do: an advance is money
handed over, not work. A certificate that only draws the advance counts for
nothing, one that mixes work and an advance counts its work.
"""
from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestDashboardAdvance(ConstructionStoreCase):

    def _approved(self, contract, item, lines):
        """An approved certificate of (quantity, is advance) lines."""
        spc = self.env.ref('construction_requests.request_type_spc')
        request = self.env['construction.request'].create({
            'request_type_id': spc.id, 'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': 40.0,
                'is_advance_payment': advance,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': quantity})],
            }) for quantity, advance in lines],
        })
        request.action_submit()
        while request.state != 'approved':
            if request.state == 'pe_review':
                request.action_pe_review()
            elif request.state == 'hr_review':
                request.action_hr_review()
            else:
                request.action_approve()
        return request

    def test_advance_drawings_are_not_subcontract_cost(self):
        if not self.env['construction.boq.cost.report']._construction_has_certificates():
            self.skipTest("construction_subcontract_boq and construction_requests_subcontract "
                          "are not installed")
        groups = self.env['res.groups']
        for xmlid in ('group_request_pe_review', 'group_request_hr_review',
                      'group_request_approver'):
            groups |= self.env.ref('construction_requests.' + xmlid)
        self.env.user.write({'group_ids': [Command.link(g.id) for g in groups]})
        partner = self.env['res.partner'].create(
            {'name': "Cedar Blockwork (dashboard test)", 'is_company': True})
        contract = self.env['construction.subcontract'].create({
            'description': "Blockwork", 'partner_id': partner.id,
            'project_id': self.project.id, 'contract_type': 'unit_price',
            'item_ids': [Command.create({
                'name': "Blockwork 200 mm", 'quantity': 900.0, 'unit_price': 40.0,
                'boq_line_id': self.item_block.id,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 900.0, 'unit_price': 40.0})],
            })],
        })
        contract.action_approve()
        item = contract.item_ids

        work = self._approved(contract, item, [(100.0, False)])        # 4000
        mixed = self._approved(contract, item, [(100.0, False), (50.0, True)])
        pure = self._approved(contract, item, [(50.0, True)])         # 2000 advance
        self.assertEqual(work.certificate_payable, 4000.0)
        self.assertEqual(mixed.certificate_payable, 6000.0)
        self.assertEqual(pure.certificate_payable, 2000.0)

        manager = new_test_user(
            self.env, 'adv_manager',
            'project.group_project_user,construction_project.group_project_manager',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        data = self.env['construction.project.dashboard'].with_user(
            manager).get_dashboard_data(project_ids=[self.project.id])
        # 4000 of work, the 4000 of work in the mixed one, nothing for the
        # advance (2000 + 2000): not the 12000 the certificates add up to.
        self.assertEqual(data['kpis']['subcontract_certified'], 8000.0)
        self.assertEqual(data['kpis']['certified_gross'], 8000.0)
        self.assertEqual(
            sum(month['subcontract'] for month in data['monthly']), 8000.0)
        self.assertEqual(data['s_curve'][-1]['actual'], 8000.0)
