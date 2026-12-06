# -*- coding: utf-8 -*-
from odoo import models


class ConstructionBoq(models.Model):
    _inherit = 'construction.boq'

    def _construction_revision_blockers(self):
        """A revision copies every item to a new one, so the quantities measured
        so far would stay on the old items and the next sheet would start again
        from nothing. Once the project has an approved measurement the change
        goes on as Variation items of this same bill."""
        reasons = super()._construction_revision_blockers()
        # counted above the user's rights: the reason must hold for whoever asks
        if self.project_id and self.env['construction.progress.period'].sudo().search_count([
                ('project_id', '=', self.project_id.id),
                ('state', '=', 'approved')], limit=1):
            reasons.append(self.env._("its project has approved measurements"))
        return reasons
