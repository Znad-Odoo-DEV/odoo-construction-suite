# -*- coding: utf-8 -*-
"""The site stores a user works in."""
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    construction_warehouse_ids = fields.Many2many(
        'stock.warehouse', 'construction_store_user_warehouse_rel', 'user_id', 'warehouse_id',
        string="Site Stores", check_company=False,
        help="The site stores a Site Storekeeper sees and works in. A user in "
             "the Site Storekeeper group reads and moves stock of these "
             "warehouses only; stock managers are not limited by this list.",
    )
