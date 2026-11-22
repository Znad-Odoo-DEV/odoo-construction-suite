# -*- coding: utf-8 -*-
"""A payment certificate, told which order it is claiming against.

The request holds the money. All this adds is which subcontract order the
certificate belongs to.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    subcontract_order_id = fields.Many2one(
        'construction.subcontract.order', string="Subcontract Order", index=True,
        ondelete='restrict', copy=False,
        help="The call-off this certificate claims against.",
    )

    @api.constrains('subcontract_order_id', 'contract_id')
    def _check_order_contract(self):
        for request in self:
            order = request.subcontract_order_id
            if (order and request.contract_id and order.contract_id
                    and order.contract_id != request.contract_id):
                raise ValidationError(self.env._(
                    "%(order)s is called off %(other)s, and this certificate "
                    "is against %(contract)s.",
                    order=order.display_name,
                    other=order.contract_id.display_name,
                    contract=request.contract_id.display_name))
