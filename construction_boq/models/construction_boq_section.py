# -*- coding: utf-8 -*-
"""A bill within the bill of quantities: Bill No. 3 - Block Works.

One record per bill, pointing at the trade it covers (the trade is a value, not
a class), and its total is the sum of its own items.
"""
from odoo import api, fields, models


class ConstructionBoqSection(models.Model):
    _name = 'construction.boq.section'
    _description = "Bill of Quantities Section"
    _order = 'boq_id, sequence, id'

    name = fields.Char(string="Bill", required=True, translate=True)
    code = fields.Char(
        string="Bill No.",
        help="The number this bill is known by on the tender: 2, 3, 4A.",
    )
    boq_id = fields.Many2one(
        'construction.boq', string="Bill of Quantities", required=True, index=True,
        ondelete='cascade',
    )
    project_id = fields.Many2one(
        related='boq_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='boq_id.company_id', store=True)
    currency_id = fields.Many2one(related='boq_id.currency_id')
    state = fields.Selection(related='boq_id.state', store=True, index=True)

    work_type_id = fields.Many2one(
        'construction.work.type', string="Discipline / Trade", index=True,
        ondelete='restrict',
        help="What this bill is. An item that does not say otherwise is this.",
    )
    discipline = fields.Selection(
        related='work_type_id.discipline', store=True, index=True,
    )
    sequence = fields.Integer(string="Sequence", default=10)
    note = fields.Text(string="Preamble")
    # A variation is priced on the approved bill, not by a new revision: a
    # revision copies every item to a new one, and the measurements, claims and
    # subcontract items made against the old items stay behind on them.
    is_variation = fields.Boolean(
        string="Variations Bill",
        help="The bill the variation orders are priced in. Each of its items "
             "names the Variation Order it comes from, and it is added to on "
             "the approved bill of quantities.",
    )

    line_ids = fields.One2many(
        'construction.boq.line', 'section_id', string="Items", copy=True,
    )
    line_count = fields.Integer(
        string="Number of Items", compute='_compute_amounts', store=True,
    )

    amount_total = fields.Monetary(
        string="Bill Total", compute='_compute_amounts', store=True,
        currency_field='currency_id',
    )
    amount_cost = fields.Monetary(
        string="Budgeted Cost", compute='_compute_amounts', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )

    @api.depends('line_ids.amount', 'line_ids.amount_cost',
                 'line_ids.display_type', 'line_ids.is_variation',
                 'line_ids.vo_request_id.state')
    def _compute_amounts(self):
        for section in self:
            priced = section.line_ids.filtered(lambda l: not l.display_type)
            section.line_count = len(priced)
            # an item a Variation Order adds is money only once the order is
            # approved; until then, or if it is rejected, it is not in the bill
            counted = priced.filtered(
                lambda l: not l.is_variation
                or l.vo_request_id.state == 'approved')
            section.amount_total = sum(counted.mapped('amount'))
            section.amount_cost = sum(counted.mapped('amount_cost'))

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for section in self:
            if section.code:
                section.display_name = "Bill %s - %s" % (section.code,
                                                         section.name or '')
            else:
                section.display_name = section.name or ''

    @api.onchange('work_type_id')
    def _onchange_work_type_id(self):
        """A bill with no name of its own takes the trade's."""
        if self.work_type_id and not self.name:
            self.name = self.work_type_id.name

    def action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.display_name,
            'res_model': 'construction.boq.line',
            'domain': [('section_id', '=', self.id)],
            'context': {'default_section_id': self.id,
                        'default_boq_id': self.boq_id.id},
            'view_mode': 'list,form',
        }
