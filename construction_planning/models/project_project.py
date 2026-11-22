# -*- coding: utf-8 -*-
"""The project, told about its programme."""
from odoo import api, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_programme_ids = fields.One2many(
        'construction.programme', 'project_id', string="Programmes",
    )
    construction_programme_count = fields.Integer(
        string="Number of Programmes", compute='_compute_construction_programme',
        store=True,
    )
    construction_programme_id = fields.Many2one(
        'construction.programme', string="Baseline Programme",
        compute='_compute_construction_programme', store=True,
        help="The one the job is being measured against.",
    )

    @api.depends('construction_programme_ids', 'construction_programme_ids.state')
    def _compute_construction_programme(self):
        for project in self:
            baseline = project.construction_programme_ids.filtered(
                lambda p: p.state == 'baseline')[:1]
            project.construction_programme_count = len(project.construction_programme_ids)
            project.construction_programme_id = baseline

    def action_open_programme(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Programmes of %s", self.display_name),
            'res_model': 'construction.programme',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'list,form',
        }
