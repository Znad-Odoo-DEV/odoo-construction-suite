# -*- coding: utf-8 -*-
"""Which payment certificate a bill answers.

The accounts department asks this question in the other direction - "what did
we pay this for" - months after the work is certified.
"""
from odoo import fields, models

from .purchase_order import SILENT_KEY


class AccountMove(models.Model):
    _inherit = 'account.move'

    # The site payment certificate a bill was made from.
    construction_request_id = fields.Many2one(
        'construction.request', string="Request", index=True, copy=False,
        domain="[('type_code', '=', 'SPC')]",
        help="The approved site payment certificate behind this document.",
    )

    def message_post(self, **kwargs):
        # "This vendor bill has been created from: PO..." is posted by the
        # purchase module on every bill raised from an order's lines.
        if self.env.context.get(SILENT_KEY):
            return self.env['mail.message']
        return super().message_post(**kwargs)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    # The kind of goods, chosen to say what the money paid for.
    construction_material_category_id = fields.Many2one(
        'product.category', string="Type of Material", index=True,
        help="The kind of goods this payment is for.")
