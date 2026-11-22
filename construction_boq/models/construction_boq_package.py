# -*- coding: utf-8 -*-
"""A package: the bill items that will be let, planned and paid for as one thing.

"Blockwork to blocks A and B" is not a bill item and it is not a bill. It is a
handful of items pulled out of two bills, and it is what a subcontract is let
against, what a programme activity tracks, and what a progress claim is grouped
into. The programme and the subcontracts both point at it.

Its value is the sum of the items in it, so a subcontract quote can be put
beside what the job was priced at without anybody adding anything up by hand.
"""
from odoo import api, fields, models


class ConstructionBoqPackage(models.Model):
    _name = 'construction.boq.package'
    _description = "Work Package"
    _order = 'project_id, sequence, id'

    name = fields.Char(string="Package", required=True)
    code = fields.Char(string="Code", index=True)
    boq_id = fields.Many2one(
        'construction.boq', string="Bill of Quantities", required=True, index=True,
        ondelete='cascade',
    )
    project_id = fields.Many2one(
        related='boq_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='boq_id.company_id', store=True)
    currency_id = fields.Many2one(related='boq_id.currency_id')

    work_type_id = fields.Many2one(
        'construction.work.type', string="Discipline / Trade", index=True,
        ondelete='restrict',
    )
    discipline = fields.Selection(
        related='work_type_id.discipline', store=True, index=True,
    )
    zone_ids = fields.Many2many(
        'construction.project.zone', string="Zones",
        domain="[('project_id', '=', project_id)]",
        help="Which parts of the job the package covers. Left empty it is all "
             "of them.",
    )
    line_ids = fields.Many2many(
        'construction.boq.line', 'construction_boq_package_line_rel', 'package_id', 'line_id',
        string="Items",
        domain="[('boq_id', '=', boq_id), ('display_type', '=', False)]",
    )

    sequence = fields.Integer(string="Sequence", default=10)
    note = fields.Text(string="Scope Description")
    active = fields.Boolean(string="Active", default=True)

    line_count = fields.Integer(
        string="Number of Items", compute='_compute_amounts', store=True,
    )
    amount_total = fields.Monetary(
        string="Package Value", compute='_compute_amounts', store=True,
        currency_field='currency_id',
    )
    amount_cost = fields.Monetary(
        string="Budgeted Cost", compute='_compute_amounts', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )

    @api.depends('line_ids.amount', 'line_ids.amount_cost')
    def _compute_amounts(self):
        for package in self:
            package.line_count = len(package.line_ids)
            package.amount_total = sum(package.line_ids.mapped('amount'))
            package.amount_cost = sum(package.line_ids.mapped('amount_cost'))

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for package in self:
            if package.code:
                package.display_name = "[%s] %s" % (package.code,
                                                    package.name or '')
            else:
                package.display_name = package.name or ''

    def action_add_whole_section(self):
        """Most packages are a whole bill. Say so in one click rather than
        ticking every item."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Pick the items"),
            'res_model': 'construction.boq.line',
            'domain': [('boq_id', '=', self.boq_id.id),
                       ('display_type', '=', False)],
            'context': {'search_default_by_section': 1},
            'view_mode': 'list',
            'target': 'new',
        }
