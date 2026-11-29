# -*- coding: utf-8 -*-
"""Which material request a bill, and the payment of it, answers.

The accounts department asks this question in the other direction - "what did
we buy this for" - months after the order is closed, and the answer used to be
a note on the bill. It is a link to the request.
"""
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    construction_request_id = fields.Many2one(
        'construction.request', string="Material Request", index=True, copy=False,
        domain="[('type_code', '=', 'MR')]",
        help="The approved material request behind this document.",
    )


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    construction_request_id = fields.Many2one(
        'construction.request', string="Material Request", index=True, copy=False,
        domain="[('type_code', '=', 'MR')]",
        help="The approved material request this payment settles.",
    )
    # The kind of goods, chosen to say what the money paid for.
    construction_material_category_id = fields.Many2one(
        'product.category', string="Type of Material", index=True,
        help="The kind of goods this payment is for.")
