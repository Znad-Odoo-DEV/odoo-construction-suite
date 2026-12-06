# -*- coding: utf-8 -*-
"""BOQ Cost Control: one row per priced item, actual against estimate."""
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestBoqCostReport(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._put_in_stock(cls.cement, 100.0)

    def test_one_row_per_priced_item(self):
        self.env.flush_all()
        rows = self.env['construction.boq.cost.report'].search([('boq_id', '=', self.boq.id)])
        self.assertEqual(rows.boq_line_id, self.item_block | self.item_plaster)
        row = self._report(self.item_block)
        self.assertEqual(row.section_id, self.item_block.section_id)
        self.assertEqual(row.project_id, self.project)
        self.assertEqual(row.boq_state, 'approved')
        self.assertAlmostEqual(row.amount_estimated, 900.0 * 45.0, 2)
        self.assertAlmostEqual(row.amount_actual, 0.0, 2)
        self.assertAlmostEqual(row.amount_remaining, 900.0 * 45.0, 2)

    def test_materials_issued_less_returns(self):
        picking = self._consumption(quantity=4.0, item=self.item_block)
        picking.button_validate()
        returned = self._return(picking, 1.0)
        returned.button_validate()
        issued, back = picking.move_ids, returned.move_ids
        # Odoo 20 signs the value: the issue is negative, the return positive.
        self.assertLess(issued.value, 0.0)
        self.assertGreater(back.value, 0.0)

        row = self._report(self.item_block)
        expected = -issued.value - back.value
        self.assertAlmostEqual(row.amount_materials, expected, 2)
        self.assertAlmostEqual(row.amount_actual, expected, 2)
        self.assertAlmostEqual(row.amount_remaining, 900.0 * 45.0 - expected, 2)
        self.assertAlmostEqual(row.used_percent, expected * 100.0 / (900.0 * 45.0), 4)
        # Nothing on the other item.
        self.assertAlmostEqual(self._report(self.item_plaster).amount_actual, 0.0, 2)

    def test_cost_control_button(self):
        action = self.boq.action_open_cost_control()
        self.assertEqual(action['res_model'], 'construction.boq.cost.report')
        self.assertEqual(action['domain'], [('boq_id', '=', self.boq.id)])
        self.env.flush_all()
        rows = self.env['construction.boq.cost.report'].search(action['domain'])
        self.assertEqual(len(rows), 2)

    def test_pivot_sums_money_not_shares(self):
        Report = self.env['construction.boq.cost.report']
        self.env.flush_all()
        [(section, estimated)] = Report._read_group(
            [('boq_id', '=', self.boq.id)], ['section_id'],
            ['amount_estimated:sum'])
        self.assertEqual(section, self.item_block.section_id)
        self.assertAlmostEqual(estimated, 900.0 * 45.0 + 500.0 * 20.0, 2)
        self.assertIsNone(Report._fields['used_percent'].aggregator)

    def test_who_reads_it(self):
        company = self.company
        common = {'company_id': company.id, 'company_ids': [Command.set(company.ids)]}
        storekeeper = new_test_user(self.env, login='construction_storekeeper',
                                    groups='stock.group_stock_user', **common)
        stock_manager = new_test_user(self.env, login='construction_stock_manager',
                                      groups='stock.group_stock_manager', **common)
        project_manager = new_test_user(
            self.env, login='construction_project_manager',
            groups='base.group_user,construction_project.group_project_manager', **common)
        domain = [('boq_id', '=', self.boq.id)]
        self.env.flush_all()
        with self.assertRaises(AccessError):
            self.env['construction.boq.cost.report'].with_user(storekeeper).search(domain)
        for user in (stock_manager, project_manager):
            rows = self.env['construction.boq.cost.report'].with_user(user).search(domain)
            self.assertEqual(len(rows), 2, user.login)
            rows.read(['amount_estimated', 'amount_actual'])
        # The storekeeper can still pick the item on a consumption.
        found = self.env['construction.boq.line'].with_user(storekeeper).name_search(
            'Blockwork', domain=[('project_id', '=', self.project.id)])
        self.assertIn(self.item_block.id, [rec_id for rec_id, _name in found])

    def test_other_company_does_not_see_it(self):
        other = self.env['res.company'].create({'name': "Other Contractor (test)"})
        self.env.flush_all()
        outsider = new_test_user(
            self.env, login='construction_outsider', groups='stock.group_stock_manager',
            company_id=other.id, company_ids=[Command.set(other.ids)])
        rows = self.env['construction.boq.cost.report'].with_user(outsider).with_context(
            allowed_company_ids=other.ids).search([('boq_id', '=', self.boq.id)])
        self.assertFalse(rows)

    def test_subcontract_certified(self):
        Report = self.env['construction.boq.cost.report']
        if not Report._construction_has_certificates():
            self.skipTest("construction_subcontract_boq and construction_requests_subcontract "
                          "are not installed")
        groups = self.env['res.groups']
        for xmlid in ('group_request_pe_review', 'group_request_hr_review',
                      'group_request_approver'):
            groups |= self.env.ref('construction_requests.' + xmlid)
        self.env.user.write({'group_ids': [Command.link(g.id) for g in groups]})
        partner = self.env['res.partner'].create(
            {'name': "Cedar Blockwork (test)", 'is_company': True})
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
        spc = self.env.ref('construction_requests.request_type_spc')

        def certificate(quantity, advance=False):
            request = self.env['construction.request'].create({
                'request_type_id': spc.id, 'project_id': self.project.id,
                'contract_id': contract.id,
                'certificate_line_ids': [Command.create({
                    'item_id': item.id, 'unit_price': 40.0,
                    'is_advance_payment': advance,
                    'claim_ids': [Command.create({
                        'sector_id': item.sector_ids.id, 'quantity': quantity})],
                })],
            })
            request.action_submit()
            return request

        approved = certificate(100.0)
        while approved.state != 'approved':
            if approved.state == 'pe_review':
                approved.action_pe_review()
            elif approved.state == 'hr_review':
                approved.action_hr_review()
            else:
                approved.action_approve()
        certificate(50.0)  # submitted, not approved: not counted
        row = self._report(self.item_block)
        self.assertAlmostEqual(row.amount_subcontract, approved.certificate_payable, 2)
        self.assertAlmostEqual(row.amount_subcontract, 4000.0, 2)
        self.assertAlmostEqual(row.amount_actual, 4000.0, 2)
