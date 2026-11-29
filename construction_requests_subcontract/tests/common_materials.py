# -*- coding: utf-8 -*-
"""Issuing materials from a site store to a subcontractor, for the tests."""
from odoo import Command, fields


class MaterialsIssueMixin:
    """Helpers for a TransactionCase: stock, an issue and a return."""

    def _stock_setup(self, company=None):
        company = company or self.env.company
        self.warehouse = self.env['stock.warehouse'].search(
            [('company_id', '=', company.id)], limit=1)
        self.product = self.env['product.product'].with_company(company).create({
            'name': "Cement 50kg %s" % company.id,
            'is_storable': True, 'standard_price': 30.0,
            'company_id': company.id})
        self.recoverable = self.env['stock.location'].create({
            'name': "Recoverable from subcontractors %s" % company.id,
            'usage': 'customer', 'company_id': company.id})
        self._stock_on_hand(self.product, self.warehouse.lot_stock_id, 20.0)

    def _stock_on_hand(self, product, location, quantity):
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': product.id, 'location_id': location.id,
            'inventory_quantity': quantity}).action_apply_inventory()

    def _done(self, picking, quantity):
        picking.action_confirm()
        picking.move_ids.quantity = quantity
        picking.move_ids.picked = True
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')
        return picking

    def _issue(self, contract, quantity):
        """A validated outgoing picking of the site store to the subcontractor."""
        warehouse = self.warehouse
        picking = self.env['stock.picking'].create({
            'picking_type_id': warehouse.out_type_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': self.recoverable.id,
            'construction_subcontract_id': contract.id,
            'move_ids': [Command.create({
                'product_id': self.product.id, 'product_uom_qty': quantity,
                'location_id': warehouse.lot_stock_id.id,
                'location_dest_id': self.recoverable.id,
                'description_picking': self.product.name})],
        })
        return self._done(picking, quantity)

    def _return_of(self, picking, quantity):
        wizard = self.env['stock.return.picking'].with_context(
            active_id=picking.id, active_ids=picking.ids,
            active_model='stock.picking').create({})
        wizard.product_return_moves.quantity = quantity
        action = wizard.action_create_returns()
        return self._done(
            self.env['stock.picking'].browse(action['res_id']), quantity)

    def _today(self):
        return fields.Date.context_today(self.env['res.users'])
