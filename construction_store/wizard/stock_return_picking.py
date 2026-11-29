# -*- coding: utf-8 -*-
"""A return comes off the BOQ item the issue was charged to."""
from odoo import models


class StockReturnPickingLine(models.TransientModel):
    _inherit = 'stock.return.picking.line'

    def _prepare_move_default_values(self, new_picking):
        vals = super()._prepare_move_default_values(new_picking)
        # The return is a copy of the move it returns, which already keeps
        # the item; said here as well so nothing between the two can drop it.
        if self.move_id.construction_boq_line_id:
            vals['construction_boq_line_id'] = self.move_id.construction_boq_line_id.id
        return vals
