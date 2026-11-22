# -*- coding: utf-8 -*-
"""Where the work is: a building, a block, a floor, a villa, a plot.

A quantity is never measured against a project. It is measured on the second
floor of block B, and a payment certificate claims it there, and a site engineer
reports it there. So the zone is a first-class thing and it nests: a project has
buildings, a building has floors, a floor has apartments.

Because zones nest, "the whole of block B" can be said without listing every
floor.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionProjectZone(models.Model):
    _name = 'construction.project.zone'
    _description = "Project Zone"
    _parent_name = 'parent_id'
    _parent_store = True
    _order = 'complete_name, id'
    _rec_names_search = ['complete_name', 'code']

    name = fields.Char(string="Zone", required=True)
    code = fields.Char(
        string="Code", index=True,
        help="Short code used on drawings and certificates: B2, GF, T-14.",
    )
    complete_name = fields.Char(
        string="Full Name", compute='_compute_complete_name',
        store=True, recursive=True, index=True,
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(related='project_id.company_id', store=True, index=True)

    parent_id = fields.Many2one(
        'construction.project.zone', string="Part of", index=True, ondelete='cascade',
        domain="[('project_id', '=', project_id), ('id', '!=', id)]",
    )
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('construction.project.zone', 'parent_id', string="Contains")
    child_count = fields.Integer(string="Zones Inside", compute='_compute_child_count')

    kind = fields.Selection(
        [
            ('building', "Building"),
            ('block', "Block"),
            ('floor', "Floor"),
            ('unit', "Unit / Villa"),
            ('area', "Area"),
            ('external', "External Works"),
        ],
        string="Kind", default='area', required=True,
    )
    sequence = fields.Integer(string="Sequence", default=10)
    area_sqm = fields.Float(
        string="Built-up Area (m²)",
        help="The area of this zone. A parent's area is its own if it is set, "
             "and the sum of what it contains if it is not.",
    )
    area_total = fields.Float(
        string="Total Area (m²)", compute='_compute_area_total',
        store=True, recursive=True,
    )
    note = fields.Text(string="Note")
    active = fields.Boolean(string="Active", default=True)

    _code_unique_per_project = models.Constraint(
        'UNIQUE(project_id, code)',
        "Two zones of one project cannot share a code.",
    )

    @api.depends('name', 'parent_id.complete_name')
    def _compute_complete_name(self):
        for zone in self:
            if zone.parent_id:
                zone.complete_name = "%s / %s" % (
                    zone.parent_id.complete_name, zone.name or '')
            else:
                zone.complete_name = zone.name or ''

    @api.depends('area_sqm', 'child_ids.area_total')
    def _compute_area_total(self):
        for zone in self:
            children = sum(zone.child_ids.mapped('area_total'))
            zone.area_total = zone.area_sqm or children

    @api.depends('child_ids')
    def _compute_child_count(self):
        for zone in self:
            zone.child_count = len(zone.child_ids)

    @api.constrains('parent_id')
    def _check_hierarchy(self):
        if self._has_cycle():
            raise ValidationError(self.env._(
                "A zone cannot contain itself."))

    @api.constrains('parent_id', 'project_id')
    def _check_same_project(self):
        for zone in self:
            if zone.parent_id and zone.parent_id.project_id != zone.project_id:
                raise ValidationError(self.env._(
                    "%(zone)s is on %(project)s but sits inside a zone of "
                    "%(other)s.",
                    zone=zone.name or '',
                    project=zone.project_id.display_name,
                    other=zone.parent_id.project_id.display_name))

    @api.depends('complete_name', 'code')
    def _compute_display_name(self):
        for zone in self:
            if zone.code:
                zone.display_name = "[%s] %s" % (zone.code, zone.complete_name or '')
            else:
                zone.display_name = zone.complete_name or ''

    def action_open_children(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Zones inside %s", self.display_name),
            'res_model': 'construction.project.zone',
            'domain': [('id', 'child_of', self.id), ('id', '!=', self.id)],
            'context': {'default_project_id': self.project_id.id,
                        'default_parent_id': self.id},
            'view_mode': 'list,form',
        }
