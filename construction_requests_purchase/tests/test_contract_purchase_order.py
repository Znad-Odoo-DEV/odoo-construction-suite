# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_subcontract_purchase_order')
class TestContractPurchaseOrder(SubcontractBillingCase):
    """A contract raises one purchase order: its items at their rates."""

    def test_one_order_from_the_items(self):
        contract = self._contract()
        agreement = self._agreement(contract)
        self._agreement(contract)  # a second call-off: the first is named
        messages = self._messages(contract)
        action = contract.action_create_purchase_order()
        order = contract.purchase_order_id
        self.assertEqual(action['res_id'], order.id)
        self.assertEqual(order.state, 'purchase')
        self.assertEqual(order.partner_id, self.partner)
        self.assertEqual(order.project_id, self.project)
        self.assertEqual(order.requisition_id, agreement)
        self.assertEqual(order.origin, contract.name)
        self.assertEqual(order.construction_subcontract_id, contract)
        self.assertEqual(order.company_id, contract.company_id)
        lines = order.order_line.sorted('id')
        self.assertEqual(lines.construction_item_id, contract.item_ids)
        self.assertEqual(lines.mapped('name'), ["Blockwork", "Plaster"])
        self.assertEqual(lines.mapped('product_qty'), [100.0, 10.0])
        self.assertEqual(lines.mapped('price_unit'), [50.0, 1000.0])
        self.assertEqual(lines.product_id, self.generic)
        for line in lines:
            self.assertEqual(line.tax_ids, self.vat)
            self.assertEqual(line.analytic_distribution,
                             {str(self.analytic.id): 100.0})
            self.assertEqual(line.qty_received_method, 'manual')
        self.assertAlmostEqual(order.amount_untaxed, 15000.0, 2)
        self.assertAlmostEqual(order.amount_tax, 750.0, 2)
        # nothing said on the contract; the vendor is not made a seller of
        # the generic service at this contract's rate
        self.assertEqual(self._messages(contract), messages)
        self.assertNotIn(self.partner, self.generic.seller_ids.partner_id)

    def test_again_opens_the_same_order_and_adds_new_items(self):
        contract = self._contract()
        contract.action_create_purchase_order()
        order = contract.purchase_order_id
        contract.action_create_purchase_order()
        self.assertEqual(contract.purchase_order_id, order)
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(self.env['purchase.order'].search_count(
            [('construction_subcontract_id', '=', contract.id)]), 1)
        contract.write({'item_ids': [Command.create({
            'name': "Screed", 'quantity': 5.0, 'unit_price': 20.0})]})
        contract.action_create_purchase_order()
        self.assertEqual(contract.purchase_order_id, order)
        self.assertEqual(len(order.order_line), 3)
        added = order.order_line.filtered(lambda l: l.name == "Screed")
        self.assertEqual(added.construction_item_id.name, "Screed")
        self.assertEqual((added.product_qty, added.price_unit), (5.0, 20.0))
        self.assertEqual(added.tax_ids, self.vat)

    def _store(self, project, company, code):
        """A site store of the project: a warehouse whose stock location
        names it (Construction Store's Project on the location)."""
        if 'construction_project_id' not in self.env['stock.location']:
            self.skipTest("Construction Store is not installed: no store has a project.")
        store = self.env['stock.warehouse'].with_company(company).create({
            'name': "%s Store" % project.name, 'code': code,
            'company_id': company.id})
        store.lot_stock_id.construction_project_id = project
        return store

    def test_order_is_for_the_project_store(self):
        store = self._store(self.project, self.company, 'FTST')
        contract = self._contract()
        contract.action_create_purchase_order()
        order = contract.purchase_order_id
        self.assertEqual(order.picking_type_id, store.in_type_id)
        # Subcontract work is a service: the order is confirmed and nothing
        # is received through the store.
        self.assertEqual(order.state, 'purchase')
        self.assertFalse(order.picking_ids)
        # Items added later go on the same order, still for the same store.
        contract.write({'item_ids': [Command.create({
            'name': "Screed", 'quantity': 5.0, 'unit_price': 20.0})]})
        contract.action_create_purchase_order()
        self.assertEqual(len(order.order_line), 3)
        self.assertEqual(order.picking_type_id, store.in_type_id)
        self.assertFalse(order.picking_ids)

    def test_order_without_a_project_store_keeps_the_default(self):
        # A store of another project, and one of the same project in another
        # company, are not this contract's store.
        other_project = self.env['project.project'].create({'name': "Harbour Villas"})
        other_store = self._store(other_project, self.company, 'MRVS')
        other_company = self.env['res.company'].create({'name': "Cedar Holding (test)"})
        foreign_store = self._store(self.project, other_company, 'FTHS')
        default = self.env['purchase.order']._get_picking_type(self.company.id)
        contract = self._contract()
        contract.action_create_purchase_order()
        order = contract.purchase_order_id
        self.assertTrue(default)
        self.assertEqual(order.picking_type_id, default)
        self.assertNotIn(order.picking_type_id,
                         other_store.in_type_id | foreign_store.in_type_id)
        self.assertEqual(order.picking_type_id.warehouse_id.company_id, self.company)

    def test_rate_only_orders_rates_without_quantities(self):
        contract = self._contract(contract_type='rate_only', items=[
            {'name': "Crane hire", 'quantity': 0.0, 'unit_price': 9000.0}])
        contract.action_create_purchase_order()
        line = contract.purchase_order_id.order_line
        self.assertEqual(line.product_qty, 0.0)
        self.assertEqual(line.price_unit, 9000.0)
        self.assertEqual(contract.purchase_order_id.state, 'purchase')

    def test_item_service_is_ordered_as_itself(self):
        service = self.env['product.template'].create({
            'name': "Waterproofing", 'type': 'service',
            'purchase_method': 'receive'})
        ordered = self.env['product.template'].create({
            'name': "Paint", 'type': 'service', 'purchase_method': 'purchase'})
        contract = self._contract(items=[
            {'name': "Waterproofing", 'quantity': 3.0, 'unit_price': 10.0,
             'product_id': service.id},
            {'name': "Paint", 'quantity': 3.0, 'unit_price': 10.0,
             'product_id': ordered.id},
        ])
        contract.action_create_purchase_order()
        lines = contract.purchase_order_id.order_line.sorted('id')
        self.assertEqual(lines[0].product_id, service.product_variant_id)
        # billed on ordered quantities would bill what was not certified
        self.assertEqual(lines[1].product_id, self.generic)

    def test_contract_without_vat_orders_without_tax(self):
        contract = self._contract(vat_applicable=False)
        contract.action_create_purchase_order()
        self.assertFalse(contract.purchase_order_id.order_line.tax_ids)

    def test_no_tax_at_the_rate_is_said(self):
        contract = self._contract(vat_percent=7.0)
        self._refused(UserError, "no purchase tax at that rate",
                      contract.action_create_purchase_order)
        self.assertFalse(contract.purchase_order_id)

    def test_draft_contract_gets_no_order(self):
        contract = self._contract()
        contract.action_reset_to_draft()
        with self.assertRaises(UserError):
            contract.action_create_purchase_order()
        self.assertFalse(contract.purchase_order_id)

    def test_only_a_purchase_user_raises_it(self):
        contract = self._contract()
        user = self.env['res.users'].create({
            'name': "Site Engineer", 'login': 'construction_site_engineer_po',
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('construction_subcontract.group_subcontract_manager').id])],
        })
        with self.assertRaises(AccessError):
            contract.with_user(user).action_create_purchase_order()
        self.assertFalse(contract.purchase_order_id)

    def test_accounts_of_another_company_are_refused(self):
        other = self.env['res.company'].create({'name': "Other Co"})
        foreign = self.env['account.account'].with_company(other).create({
            'code': '230902', 'name': "Retention elsewhere",
            'account_type': 'liability_current', 'company_ids': [Command.set(other.ids)]})
        contract = self._contract()
        with self.assertRaises(UserError):
            contract.write({'retention_account_id': foreign.id})
