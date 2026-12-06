# -*- coding: utf-8 -*-
"""A bill of quantities opens its own cost control."""
from odoo import models


class ConstructionBoq(models.Model):
    _inherit = 'construction.boq'

    def action_open_cost_control(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'construction_store.action_construction_boq_cost_report')
        action.update({
            'name': self.env._("Cost Control of %s", self.display_name),
            'domain': [('boq_id', '=', self.id)],
            # Whatever state the bill is in: a superseded revision still has
            # what was spent against it.
            'context': {'search_default_group_section': 1},
            'views': [(False, 'list'), (False, 'pivot'), (False, 'graph')],
            'view_mode': 'list,pivot,graph',
        })
        return action
