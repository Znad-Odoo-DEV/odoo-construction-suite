# -*- coding: utf-8 -*-
"""A return comes off the BOQ item the issue was charged to."""
from odoo import models


class StockPicking(models.Model):
    # Odoo 20 dropped the return wizard: the return is a draft picking built
    # by stock.picking, which asks this method for each returned move.
    _inherit = 'stock.picking'

    def _prepare_return_move_default_values(self, move_id):
        vals = super()._prepare_return_move_default_values(move_id)
        # The return is a copy of the move it returns, which already keeps
        # the item; said here as well so nothing between the two can drop it.
        if move_id.construction_boq_line_id:
            vals['construction_boq_line_id'] = move_id.construction_boq_line_id.id
        return vals
