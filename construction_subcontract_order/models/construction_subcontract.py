# -*- coding: utf-8 -*-
"""A subcontract, told about the orders called off it."""
from odoo import api, fields, models


class ConstructionSubcontract(models.Model):
    _inherit = 'construction.subcontract'

    order_ids = fields.One2many(
        'construction.subcontract.order', 'contract_id', string="Orders",
    )
    order_count = fields.Integer(
        string="Number of Orders", compute='_compute_order_count',
    )

    @api.depends('order_ids')
    def _compute_order_count(self):
        for contract in self:
            contract.order_count = len(contract.order_ids)

    def action_open_orders(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Orders on %s", self.display_name),
            'res_model': 'construction.subcontract.order',
            'domain': [('contract_id', '=', self.id)],
            'context': {'default_contract_id': self.id,
                        'default_project_id': self.project_id.id},
            'view_mode': 'list,form',
        }
