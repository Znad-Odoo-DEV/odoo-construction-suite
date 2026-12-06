# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_small_fixes')
class TestContractSmallFixes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Small Fix Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Small Fix Subcontractor", 'is_company': True})

    def _contract(self, **vals):
        return self.env['construction.subcontract'].create(dict({
            'description': "Small fix contract",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': 'unit_price',
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Item", 'quantity': 10.0, 'unit_price': 5.0})],
        }, **vals))

    def test_progress_percent_is_a_fraction_of_one(self):
        contract = self._contract(on_progressive=True)
        contract.progressive_percent = 0.8
        self.assertEqual(contract.progressive_percent, 0.8)
        contract.progressive_percent = 0.0
        contract.progressive_percent = 1.0
        with self.assertRaises(ValidationError):
            contract.progressive_percent = 1.5
        with self.assertRaises(ValidationError):
            contract.progressive_percent = -0.1

    def test_progress_percent_is_typed_as_a_percentage(self):
        arch = self.env['construction.subcontract'].get_view(
            self.env.ref('construction_subcontract.view_construction_subcontract_form').id)['arch']
        self.assertRegex(
            arch, r'<field name="progressive_percent"[^>]*widget="percentage"')

    def test_bare_draft_contract_can_be_deleted(self):
        contract = self._contract()
        contract.unlink()
        self.assertFalse(contract.exists())

    def test_contract_with_a_certificate_is_not_deleted(self):
        if 'construction.request' not in self.env:
            self.skipTest("payment certificates not installed")
        spc = self.env.ref('construction_requests.request_type_spc')
        contract = self._contract()
        request = self.env['construction.request'].create({
            'request_type_id': spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
        })
        with self.assertRaises(UserError):
            contract.unlink()
        self.assertTrue(contract.exists())
        request.unlink()
        contract.unlink()
        self.assertFalse(contract.exists())
