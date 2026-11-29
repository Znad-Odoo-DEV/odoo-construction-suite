# -*- coding: utf-8 -*-
"""What a material request turned into: orders, bills, payments.

A request that was approved and then bought against is answered; one that was
approved and never ordered is a question for somebody. The counts are on the
request so that question can be asked from where the request is read.
"""
from odoo import api, fields, models


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    purchase_order_ids = fields.One2many(
        'purchase.order', 'construction_request_id', string="Purchase Orders")
    purchase_order_count = fields.Integer(
        string="Orders", compute='_compute_purchase_counts')
    purchase_bill_count = fields.Integer(
        string="Bills", compute='_compute_purchase_counts')
    # A payment certificate claims against a purchase agreement - the
    # subcontract's call-off.
    requisition_id = fields.Many2one(
        'purchase.requisition', string="Purchase Agreement", index=True,
        copy=False, ondelete='restrict',
        help="The agreement (call-off of the subcontract) this certificate "
             "claims against.")

    @api.depends('purchase_order_ids')
    def _compute_purchase_counts(self):
        # Read as the system: a storekeeper raising a request has no rights on
        # purchase orders or on bills, and a count they cannot see reads as
        # zero, which is a different statement from "nothing was ordered".
        counts = {}
        for model, key in (('purchase.order', 'orders'), ('account.move', 'bills')):
            grouped = self.env[model].sudo()._read_group(
                [('construction_request_id', 'in', self._origin.ids)],
                ['construction_request_id'], ['__count'])
            counts[key] = {request.id: count for request, count in grouped}
        for request in self:
            record_id = request._origin.id or request.id
            request.purchase_order_count = counts['orders'].get(record_id, 0)
            request.purchase_bill_count = counts['bills'].get(record_id, 0)

    def action_open_purchase_orders(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Orders for %s", self.display_name),
            'res_model': 'purchase.order',
            'domain': [('construction_request_id', '=', self.id)],
            'view_mode': 'list,form',
            'context': {'default_construction_request_id': self.id},
        }

    def action_open_purchase_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Bills for %s", self.display_name),
            'res_model': 'account.move',
            'domain': [('construction_request_id', '=', self.id)],
            'view_mode': 'list,form',
            'context': {'default_construction_request_id': self.id,
                        'default_move_type': 'in_invoice'},
        }
