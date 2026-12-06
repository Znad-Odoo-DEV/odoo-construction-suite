# -*- coding: utf-8 -*-
"""What a payment certificate turned into: its bills.

A certificate that was approved and then billed is answered; one that was
approved and never billed is a question for somebody. The count is on the
request so that question can be asked from where the request is read.
"""
from odoo import fields, models


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    purchase_bill_count = fields.Integer(
        string="Bills", compute='_compute_purchase_bill_count')
    # A payment certificate claims against a purchase agreement - the
    # subcontract's call-off.
    requisition_id = fields.Many2one(
        'purchase.requisition', string="Purchase Agreement", index=True,
        copy=False, ondelete='restrict',
        help="The agreement (call-off of the subcontract) this certificate "
             "claims against.")

    def _compute_purchase_bill_count(self):
        # Read as the system: a site engineer raising a certificate has no
        # rights on bills, and a count they cannot see reads as zero, which is
        # a different statement from "nothing was billed".
        grouped = self.env['account.move'].sudo()._read_group(
            [('construction_request_id', 'in', self._origin.ids)],
            ['construction_request_id'], ['__count'])
        counts = {request.id: count for request, count in grouped}
        for request in self:
            record_id = request._origin.id or request.id
            request.purchase_bill_count = counts.get(record_id, 0)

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
