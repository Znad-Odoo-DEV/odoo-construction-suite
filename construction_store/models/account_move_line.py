# -*- coding: utf-8 -*-
"""A vendor bill line says which BOQ item the money went on.

Filled from the purchase order line, or by hand on a bill that has no order.
A refund made from the bill keeps it, so what is credited comes off the same
item it was charged to.
"""
from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    construction_boq_line_id = fields.Many2one(
        'construction.boq.line', string="BOQ Item", index='btree_not_null', copy=True,
        ondelete='restrict',
        domain="[('display_type', '=', False), ('state', '=', 'approved')]",
        help="The item of the project's approved bill of quantities this line "
             "was bought for. Products that are stocked are counted against "
             "the item when they are issued from the store, not here.",
    )
