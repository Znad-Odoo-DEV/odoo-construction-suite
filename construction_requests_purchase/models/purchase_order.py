# -*- coding: utf-8 -*-
"""Which material request this order answers."""
from odoo import fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    construction_request_id = fields.Many2one(
        'construction.request', string="Material Request", index=True, copy=False,
        domain="[('type_code', '=', 'MR')]", tracking=True,
        help="The approved material request this order was raised against.",
    )
    construction_request_project_id = fields.Many2one(
        related='construction_request_id.project_id', string="Request Project", readonly=True)

    # The part of the job the order is for. The same sector name can occur in
    # more than one project, and a purchase order carries no project to
    # disambiguate it with, so it is kept as a name, which is what the accounts
    # department reads it as.
    construction_sector = fields.Char(
        string="Sector", help="The part of the works this order is for, as the "
                              "material request stated it.")

    # The kind of goods is a product category, which carries the expense
    # account it is booked to; the order names the category.
    construction_material_category_id = fields.Many2one(
        'product.category', string="Type of Material", index=True,
        help="The kind of goods this order is for, as the material request "
             "classed it.")
