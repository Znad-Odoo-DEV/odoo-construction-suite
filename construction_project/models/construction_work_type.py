# -*- coding: utf-8 -*-
"""What the work is: the disciplines, and the trades under them.

One hierarchy, not two lists. The top of it is the discipline a work package is
tendered and run under - structural, architectural, electrical, mechanical,
plumbing, fire fighting - and under each of those are the trades that discipline
is actually built out of. Blockwork is under architectural; cable containment is
under electrical; a chilled water pipe is under mechanical.

Why one hierarchy matters: a bill of quantities is grouped by discipline, a
subcontract is let by discipline, and progress is reported by trade. If the
discipline were a separate field beside the trade, the two would disagree the
first time somebody typed the wrong pair. Here the discipline is read off the
trade, and cannot be wrong.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionWorkType(models.Model):
    _name = 'construction.work.type'
    _description = "Work Type"
    _parent_name = 'parent_id'
    _parent_store = True
    _order = 'complete_name, id'
    _rec_names_search = ['complete_name', 'code']

    name = fields.Char(string="Work Type", required=True, translate=True)
    code = fields.Char(
        string="Code", index=True,
        help="The code this trade is known by on the bill: BW, EL-1, HV.",
    )
    complete_name = fields.Char(
        string="Full Name", compute='_compute_complete_name',
        store=True, recursive=True, index=True,
    )
    parent_id = fields.Many2one(
        'construction.work.type', string="Under", index=True, ondelete='restrict',
        domain="[('id', '!=', id)]",
    )
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('construction.work.type', 'parent_id', string="Trades")

    discipline = fields.Selection(
        [
            ('preliminaries', "Preliminaries"),
            ('substructure', "Substructure"),
            ('structural', "Structural"),
            ('architectural', "Architectural"),
            ('finishes', "Finishes"),
            ('electrical', "Electrical"),
            ('mechanical', "Mechanical / HVAC"),
            ('plumbing', "Plumbing / Drainage"),
            ('fire', "Fire Fighting"),
            ('elv', "ELV / Low Current"),
            ('external', "External Works"),
            ('other', "Other"),
        ],
        string="Discipline", compute='_compute_discipline',
        store=True, readonly=False, recursive=True, index=True,
        help="Set it on the top of the branch; everything under it inherits it.",
    )
    is_mep = fields.Boolean(
        string="MEP", compute='_compute_is_mep', store=True,
        help="Mechanical, electrical or plumbing - the services trades, which "
             "are procured, coordinated and inspected apart from the builder's work.",
    )

    uom_id = fields.Many2one(
        'uom.uom', string="Default Unit",
        help="What this trade is normally measured in: m², m³, lm, number, "
             "lump sum. A bill line takes it from here unless it says otherwise.",
    )
    sequence = fields.Integer(string="Sequence", default=10)
    note = fields.Text(string="Note")
    color = fields.Integer(string="Colour")
    active = fields.Boolean(string="Active", default=True)

    _code_unique = models.Constraint(
        'UNIQUE(code)',
        "Two work types cannot share a code.",
    )

    @api.depends('name', 'parent_id.complete_name')
    def _compute_complete_name(self):
        for work in self:
            if work.parent_id:
                work.complete_name = "%s / %s" % (
                    work.parent_id.complete_name, work.name or '')
            else:
                work.complete_name = work.name or ''

    @api.depends('parent_id.discipline')
    def _compute_discipline(self):
        """A trade belongs to the discipline of the branch it hangs from.

        readonly=False, so the top of a branch can be given one by hand; every
        child then follows it, and follows it again when it is corrected.
        """
        for work in self:
            if work.parent_id:
                work.discipline = work.parent_id.discipline
            elif not work.discipline:
                work.discipline = 'other'

    @api.depends('discipline')
    def _compute_is_mep(self):
        for work in self:
            work.is_mep = work.discipline in ('electrical', 'mechanical',
                                              'plumbing', 'fire', 'elv')

    @api.constrains('parent_id')
    def _check_hierarchy(self):
        if self._has_cycle():
            raise ValidationError(self.env._(
                "A work type cannot sit under itself."))

    @api.depends('complete_name', 'code')
    def _compute_display_name(self):
        for work in self:
            if work.code:
                work.display_name = "[%s] %s" % (work.code, work.complete_name or '')
            else:
                work.display_name = work.complete_name or ''
