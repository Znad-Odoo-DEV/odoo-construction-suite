# -*- coding: utf-8 -*-
"""The project, told how far along it is - as a division, not an opinion."""
from odoo import api, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_progress_ids = fields.One2many(
        'construction.progress.period', 'project_id', string="Measurements",
    )
    construction_progress_count = fields.Integer(
        string="Number of Measurements", compute='_compute_construction_progress',
    )
    construction_amount_earned = fields.Monetary(
        string="Earned to Date", compute='_compute_construction_progress',
        currency_field='currency_id',
    )
    construction_percent_complete = fields.Float(
        string="Complete %", compute='_compute_construction_progress',
    )

    @api.depends('construction_progress_ids.state', 'construction_progress_ids.amount_period',
                 'construction_boq_amount')
    def _compute_construction_progress(self):
        for project in self:
            approved = project.construction_progress_ids.filtered(
                lambda period: period.state == 'approved')
            project.construction_progress_count = len(project.construction_progress_ids)
            project.construction_amount_earned = sum(approved.mapped('amount_period'))
            project.construction_percent_complete = (
                project.construction_amount_earned / project.construction_boq_amount * 100.0
                if project.construction_boq_amount else 0.0)

    def action_open_progress(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Measurements of %s", self.display_name),
            'res_model': 'construction.progress.period',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'list,form',
        }
