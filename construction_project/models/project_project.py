# -*- coding: utf-8 -*-
"""The construction project - Odoo's project, told what a construction job is.

Not a second model beside project.project: the fields below belong on the
project itself.

What a contractor needs on the project and Odoo does not give: who the employer
and the consultant are, what the contract is worth, how big the thing is, and
when it is supposed to start and finish. Everything else - the zones, the bill,
the programme, the progress - hangs off it in its own model.
"""
from odoo import api, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_code = fields.Char(
        string="Project Code", index=True, copy=False, tracking=True,
        help="The number this job is known by: PRJ-2024-017.",
    )
    is_construction = fields.Boolean(
        string="Construction Project", tracking=True,
        help="Turns on the bill of quantities, the programme and the progress "
             "reporting for this project.",
    )

    # who
    construction_client_id = fields.Many2one(
        'res.partner', string="Employer", tracking=True,
        help="Who the contract is with - the client the certificates are raised on.",
    )
    construction_consultant_id = fields.Many2one(
        'res.partner', string="Project Consultant", tracking=True,
        help="Who approves the work and signs the certificates.",
    )
    construction_main_contractor_id = fields.Many2one(
        'res.partner', string="Main Contractor", tracking=True,
        help="Set when we are the subcontractor rather than the main contractor.",
    )

    # what it is
    construction_contract_value = fields.Monetary(
        string="Contract Value", currency_field='currency_id', tracking=True,
    )
    construction_currency_id = fields.Many2one(related='currency_id', string="Contract Currency")
    construction_plot_no = fields.Char(string="Plot No.")
    construction_location = fields.Char(string="Location")
    construction_built_up_area = fields.Float(
        string="Built-up Area (m²)",
        help="Typed here if it is known before the zones are broken down; the "
             "zones' own total is shown beside it.",
    )
    construction_zone_area = fields.Float(
        string="Area from Zones (m²)", compute='_compute_zone_figures',
    )
    construction_floors = fields.Integer(string="Floors")
    construction_units = fields.Integer(string="Units")

    # when
    construction_date_award = fields.Date(string="Award Date", tracking=True)
    construction_date_start = fields.Date(string="Site Start", tracking=True)
    construction_duration_days = fields.Integer(
        string="Contract Duration (days)", tracking=True,
    )
    construction_date_completion = fields.Date(
        string="Contractual Completion", compute='_compute_date_completion',
        store=True, readonly=False, tracking=True,
        help="Worked out from the site start and the duration, and overridable "
             "when an extension of time is granted.",
    )
    construction_eot_days = fields.Integer(
        string="Extension of Time (days)", tracking=True,
    )

    construction_zone_ids = fields.One2many(
        'construction.project.zone', 'project_id', string="Zones",
    )
    construction_zone_count = fields.Integer(
        string="Number of Zones", compute='_compute_zone_figures',
    )

    @api.depends('construction_zone_ids.area_total', 'construction_zone_ids.parent_id')
    def _compute_zone_figures(self):
        """The area of a project is the area of its top zones.

        Only the top ones: a floor's area is already inside its building's.
        """
        for project in self:
            zones = project.construction_zone_ids
            project.construction_zone_count = len(zones)
            project.construction_zone_area = sum(
                zone.area_total for zone in zones if not zone.parent_id)

    @api.depends('construction_date_start', 'construction_duration_days', 'construction_eot_days')
    def _compute_date_completion(self):
        from datetime import timedelta
        for project in self:
            if project.construction_date_start and project.construction_duration_days:
                project.construction_date_completion = project.construction_date_start + timedelta(
                    days=project.construction_duration_days + (project.construction_eot_days or 0))
            elif not project.construction_date_completion:
                project.construction_date_completion = False

    def action_open_zones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Zones of %s", self.display_name),
            'res_model': 'construction.project.zone',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'list,form',
        }
