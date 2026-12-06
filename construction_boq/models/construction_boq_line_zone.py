# -*- coding: utf-8 -*-
"""How much of an item is in which part of the building.

A bill says nine hundred square metres of blockwork. The site says the ground
floor is done. Nobody can turn the second sentence into money until somebody
has said how much of the nine hundred was on the ground floor - and that is
this record, and nothing else in the system can stand in for it.

The quantity is the fact and the percentage is arithmetic.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionBoqLineZone(models.Model):
    _name = 'construction.boq.line.zone'
    _description = "Bill Item by Zone"
    _order = 'line_id, zone_id'
    _rec_name = 'zone_id'

    line_id = fields.Many2one(
        'construction.boq.line', string="Item", required=True, index=True,
        ondelete='cascade',
    )
    zone_id = fields.Many2one(
        'construction.project.zone', string="Zone", required=True, index=True,
        ondelete='restrict',
    )
    boq_id = fields.Many2one(related='line_id.boq_id', store=True, index=True)
    project_id = fields.Many2one(
        related='line_id.project_id', store=True, index=True,
    )
    section_id = fields.Many2one(
        related='line_id.section_id', store=True, index=True,
    )
    work_type_id = fields.Many2one(
        related='line_id.work_type_id', store=True, index=True,
    )
    currency_id = fields.Many2one(related='line_id.currency_id')
    uom_id = fields.Many2one(related='line_id.uom_id')

    quantity = fields.Float(
        string="Quantity", digits='Product Unit', required=True, default=0.0,
    )
    unit_price = fields.Monetary(
        related='line_id.unit_price', string="Rate", aggregator=None,
    )
    amount = fields.Monetary(
        string="Value", compute='_compute_amount', store=True,
        currency_field='currency_id',
        help="What this much of this item is worth at the bill rate. It is "
             "the ceiling on what can ever be certified for it here.",
    )

    @api.depends('quantity', 'line_id.unit_price')
    def _compute_amount(self):
        for split in self:
            split.amount = split.quantity * split.line_id.unit_price

    _line_zone_unique = models.Constraint(
        'UNIQUE(line_id, zone_id)',
        "An item can only be split into a zone once. Change the quantity "
        "rather than adding a second row.",
    )

    @api.constrains('zone_id', 'line_id')
    def _check_same_project(self):
        for split in self:
            if split.zone_id.project_id != split.line_id.project_id:
                raise ValidationError(self.env._(
                    "%(zone)s is not a zone of %(project)s.",
                    zone=split.zone_id.display_name,
                    project=split.line_id.project_id.display_name))
