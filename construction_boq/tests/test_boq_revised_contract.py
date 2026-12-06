# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestBoqRevisedContractAndGroupBy(TransactionCase):
    """Revised contract value, and non-additive fields never summed in a group."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.project = cls.env['project.project'].create({
            'name': "Revised Tower", 'is_construction': True,
            'construction_contract_value': 100000.0})
        cls.approver = cls.env['res.users'].with_context(
            no_reset_password=True).create({
                'name': "Rev Approver", 'login': 'rev_approver',
                'company_id': cls.company.id,
                'company_ids': [Command.set(cls.company.ids)],
                'group_ids': [Command.set([
                    cls.env.ref('base.group_user').id,
                    cls.env.ref('construction_requests.group_request_approver').id])],
            })

    def _vo(self, amount, project=None):
        return self.env['construction.request'].create({
            'request_type_id': self.env.ref('construction_requests.request_type_vo').id,
            'project_id': (project or self.project).id,
            'company_id': self.company.id,
            'description': "VO", 'amount': amount})

    def _revised(self):
        self.project.invalidate_recordset()
        return self.project.construction_revised_contract_value

    def test_no_vo_equals_contract_value(self):
        self.assertEqual(self._revised(), 100000.0)

    def test_only_approved_vo_counts(self):
        draft = self._vo(5000.0)
        self.assertEqual(self._revised(), 100000.0)
        refused = self._vo(7000.0)
        refused.sudo()._flow_write({'state': 'rejected'})
        self.assertEqual(self._revised(), 100000.0)
        draft.sudo()._flow_write({'state': 'to_approve'})
        draft.with_user(self.approver).action_approve()
        self.assertEqual(draft.state, 'approved')
        self.assertEqual(self._revised(), 105000.0)
        other = self.env['project.project'].create({
            'name': "Other", 'is_construction': True})
        self.assertEqual(other.construction_revised_contract_value, 0.0)
        # what was typed is not overwritten
        self.assertEqual(self.project.construction_contract_value, 100000.0)

    def test_group_by_does_not_sum_non_additive_fields(self):
        product = self.env['product.product'].create({
            'name': "Cement", 'type': 'consu'})
        product2 = self.env['product.product'].create({
            'name': "Sand", 'type': 'consu'})
        boq = self.env['construction.boq'].create({
            'project_id': self.project.id, 'company_id': self.company.id,
            'currency_id': self.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Floors", 'code': '1',
                'line_ids': [Command.create({
                    'name': "Tiling", 'code': '1.01', 'quantity': 380.0,
                    'unit_price': 50.0})]})]})
        item = boq.section_ids.line_ids
        self.env['construction.boq.material'].create([
            {'boq_line_id': item.id, 'product_id': product.id, 'rate': 2.0,
             'waste_percent': 5.0},
            {'boq_line_id': item.id, 'product_id': product2.id, 'rate': 3.0,
             'waste_percent': 5.0}])
        Mat = self.env['construction.boq.material']
        for fname in ('item_quantity', 'rate', 'waste_percent'):
            self.assertFalse(Mat._fields[fname].aggregator, fname)
        groups = Mat.formatted_read_group(
            [('boq_line_id', '=', item.id)], ['boq_line_id'],
            ['quantity:sum'])
        self.assertEqual(len(groups), 1)
        for fname in ('item_quantity', 'rate', 'waste_percent'):
            self.assertNotIn(fname, groups[0])
        Line = self.env['construction.boq.line']
        for fname in ('unit_price', 'cost_unit', 'labour_hours_rate',
                      'margin_percent'):
            self.assertFalse(Line._fields[fname].aggregator, fname)
        self.assertFalse(self.env['construction.boq.line.zone']._fields['unit_price'].aggregator)
