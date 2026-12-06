# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

NO_LIMIT = 10000000000


@tagged('post_install', '-at_install', 'construction_subcontract_rate_only')
class TestRateOnlyContract(TransactionCase):
    """A rate only contract agrees the rates and no quantities."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Rate Only Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Rate Only Subcontractor", 'is_company': True})
        cls.Contract = cls.env['construction.subcontract']

    def _contract(self, contract_type, quantity=0.0, unit_price=50.0,
                  sector_quantity=0.0, items=1, **vals):
        return self.Contract.create(dict({
            'description': "Test %s" % contract_type,
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Item %s" % n,
                'quantity': quantity,
                'unit_price': unit_price,
                'sector_ids': [Command.create({
                    'name': "Sector %s" % n,
                    'quantity': sector_quantity,
                    'unit_price': unit_price,
                })],
            }) for n in range(items)],
        }, **vals))

    def test_rate_only_approves_without_quantities(self):
        contract = self._contract('rate_only', sector_quantity=NO_LIMIT)
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')

    def test_rate_only_has_no_total_and_no_limit(self):
        contract = self._contract('rate_only', sector_quantity=NO_LIMIT, quantity=5.0)
        sector = contract.item_ids.sector_ids
        self.assertEqual(contract.amount_untaxed, 0.0)
        self.assertEqual(contract.amount_total, 0.0)
        self.assertEqual(contract.item_ids.amount, 0.0)
        self.assertEqual(sector.amount, 0.0)
        self.assertEqual(sector.quantity_remaining, 0.0)
        self.assertEqual(sector.percent_done, 0.0)
        self.assertEqual(contract.amount_remaining, 0.0)
        self.assertEqual(contract.percent_certified, 0.0)

    def test_rate_only_certified_is_what_was_done(self):
        contract = self._contract('rate_only', sector_quantity=NO_LIMIT)
        sector = contract.item_ids.sector_ids
        # nothing certifies on its own in this module, so stand in for the bridge
        type(sector)._certified_quantities = lambda recs: {s.id: 4.0 for s in recs}
        self.addCleanup(
            lambda: type(sector).__dict__.get('_certified_quantities')
            and delattr(type(sector), '_certified_quantities'))
        sector.invalidate_recordset()
        contract.invalidate_recordset()
        self.assertEqual(sector.quantity_certified, 4.0)
        # nothing is "left" of a contract that has no total
        self.assertEqual(sector.quantity_remaining, 0.0)
        # with construction_requests_subcontract installed the figure comes from the
        # approved certificates instead (covered by its own tests)
        if 'certificate_ids' not in contract._fields:
            self.assertEqual(contract.amount_certified, 4.0 * 50.0)
        self.assertEqual(contract.amount_remaining, 0.0)

    def test_rate_only_without_items_is_refused(self):
        contract = self.Contract.create({
            'description': "Empty", 'partner_id': self.partner.id,
            'project_id': self.project.id, 'contract_type': 'rate_only'})
        with self.assertRaises(UserError):
            contract.action_approve()
        self.assertEqual(contract.state, 'draft')

    def test_rate_only_item_without_a_rate_is_refused(self):
        contract = self._contract('rate_only', unit_price=0.0)
        with self.assertRaises(UserError):
            contract.action_approve()
        self.assertEqual(contract.state, 'draft')

    def test_changing_type_recomputes_the_amounts(self):
        contract = self._contract('unit_price', quantity=10.0, sector_quantity=10.0)
        self.assertEqual(contract.amount_untaxed, 500.0)
        contract.contract_type = 'rate_only'
        self.assertEqual(contract.amount_untaxed, 0.0)
        self.assertEqual(contract.item_ids.sector_ids.amount, 0.0)
        contract.contract_type = 'unit_price'
        self.assertEqual(contract.amount_untaxed, 500.0)
        self.assertEqual(contract.item_ids.sector_ids.amount, 500.0)

    # ---- the other kinds behave as before ----------------------------
    def test_unit_price_with_quantities_is_unchanged(self):
        contract = self._contract('unit_price', quantity=10.0, sector_quantity=10.0)
        sector = contract.item_ids.sector_ids
        self.assertEqual(contract.amount_untaxed, 500.0)
        self.assertEqual(sector.amount, 500.0)
        self.assertEqual(sector.quantity_remaining, 10.0)
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')

    def test_unit_price_with_no_quantity_has_no_amount_and_a_limit(self):
        contract = self._contract('unit_price', quantity=0.0, sector_quantity=0.0)
        self.assertEqual(contract.amount_untaxed, 0.0)
        self.assertEqual(contract.item_ids.sector_ids.quantity_remaining, 0.0)

    def test_unit_price_without_items_is_still_refused(self):
        contract = self.Contract.create({
            'description': "Empty", 'partner_id': self.partner.id,
            'project_id': self.project.id, 'contract_type': 'unit_price'})
        with self.assertRaises(UserError):
            contract.action_approve()

    def test_unit_price_item_without_rate_is_not_blocked_as_before(self):
        # only rate only contracts need a rate on every item
        contract = self._contract('unit_price', quantity=2.0, unit_price=0.0)
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')

    def test_lump_sum_is_unchanged(self):
        contract = self._contract('lump_sum', quantity=1.0, unit_price=1000.0,
                                  sector_quantity=1.0)
        self.assertEqual(contract.amount_untaxed, 1000.0)
        self.assertEqual(contract.item_ids.sector_ids.quantity_remaining, 1.0)
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')
