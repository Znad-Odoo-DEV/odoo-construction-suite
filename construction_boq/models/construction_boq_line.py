# -*- coding: utf-8 -*-
"""One priced item: a description, a unit, a quantity and a rate.

Every trade shares this one table; the trade they belong to is a column.

Two rates, not one. The rate the item is sold at, and what it is budgeted to
cost - because the question a commercial manager asks about a subcontract quote
is not "is it a lot of money" but "is it under what we priced", and that cannot
be answered by a system that only knows the selling rate.

A line can also be a heading or a note, the way Odoo's own order lines can, so
the preamble a bill needs sits where it belongs instead of in a text field
nobody prints.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionBoqLine(models.Model):
    _name = 'construction.boq.line'
    _description = "Bill of Quantities Item"
    _order = 'boq_id, section_sequence, sequence, id'
    _check_company_auto = True

    name = fields.Text(string="Description", required=True)
    code = fields.Char(
        string="Item No.", index=True,
        help="The item reference on the tender: 3.02, A/14.",
    )
    section_id = fields.Many2one(
        'construction.boq.section', string="Bill", required=True, index=True,
        ondelete='cascade',
    )
    boq_id = fields.Many2one(
        'construction.boq', related='section_id.boq_id', string="Bill of Quantities",
        store=True, index=True, ondelete='cascade',
    )
    project_id = fields.Many2one(
        related='section_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='section_id.company_id', store=True)
    currency_id = fields.Many2one(related='section_id.currency_id')
    state = fields.Selection(related='boq_id.state', store=True, index=True)
    section_sequence = fields.Integer(
        related='section_id.sequence', string="Bill Sequence",
        store=True, index=True,
    )
    sequence = fields.Integer(string="Sequence", default=10)

    display_type = fields.Selection(
        [
            ('line_section', "Heading"),
            ('line_note', "Note"),
        ],
        string="Kind", default=False,
        help="A heading or a note carries no quantity and no money.",
    )

    work_type_id = fields.Many2one(
        'construction.work.type', string="Work Type", index=True, ondelete='restrict',
        compute='_compute_work_type_id', store=True, readonly=False,
        help="What trade this item is. It follows the bill unless it is "
             "changed - a bill of finishes can still hold one electrical item.",
    )
    discipline = fields.Selection(
        related='work_type_id.discipline', store=True, index=True,
    )
    product_id = fields.Many2one(
        'product.product', string="Product",
        help="Set only when the item is a thing that is bought and stocked.",
    )

    uom_id = fields.Many2one(
        'uom.uom', string="Unit", compute='_compute_uom_id',
        store=True, readonly=False,
    )
    quantity = fields.Float(
        string="Quantity", digits='Product Unit', default=0.0,
    )
    unit_price = fields.Monetary(
        string="Rate", currency_field='currency_id',
        help="What the item is sold to the employer at.",
    )
    amount = fields.Monetary(
        string="Amount", compute='_compute_amount', store=True,
        currency_field='currency_id',
    )

    cost_unit = fields.Monetary(
        string="Budget Rate", currency_field='currency_id',
        groups='construction_project.group_project_manager',
        help="What the item is budgeted to cost us. A subcontract rate above "
             "this one is losing money on that item.",
    )
    amount_cost = fields.Monetary(
        string="Budgeted Cost", compute='_compute_amount', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_amount = fields.Monetary(
        string="Margin", compute='_compute_amount', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_percent = fields.Float(
        string="Margin %", compute='_compute_amount', store=True,
        groups='construction_project.group_project_manager',
    )

    zone_ids = fields.One2many(
        'construction.boq.line.zone', 'line_id', string="Split by Zone",
    )
    quantity_allocated = fields.Float(
        string="Allocated", compute='_compute_allocation', store=True,
        digits='Product Unit',
    )
    quantity_unallocated = fields.Float(
        string="Unallocated", compute='_compute_allocation', store=True,
        digits='Product Unit',
        help="What is left of the item quantity once the zones have had "
             "their share. It is allowed to be anything; it is shown so a "
             "take-off that does not add up is visible.",
    )

    note = fields.Text(string="Remark")

    @api.depends('quantity', 'unit_price', 'cost_unit', 'display_type')
    def _compute_amount(self):
        for line in self:
            if line.display_type:
                line.amount = line.amount_cost = 0.0
                line.margin_amount = line.margin_percent = 0.0
                continue
            line.amount = line.quantity * line.unit_price
            line.amount_cost = line.quantity * line.cost_unit
            line.margin_amount = line.amount - line.amount_cost
            line.margin_percent = (
                line.margin_amount / line.amount * 100.0 if line.amount else 0.0)

    @api.depends('section_id.work_type_id')
    def _compute_work_type_id(self):
        for line in self:
            if not line.work_type_id:
                line.work_type_id = line.section_id.work_type_id

    @api.depends('work_type_id.uom_id', 'product_id')
    def _compute_uom_id(self):
        for line in self:
            if line.uom_id:
                continue
            if line.product_id:
                line.uom_id = line.product_id.uom_id
            elif line.work_type_id.uom_id:
                line.uom_id = line.work_type_id.uom_id

    @api.depends('zone_ids.quantity', 'quantity')
    def _compute_allocation(self):
        for line in self:
            line.quantity_allocated = sum(line.zone_ids.mapped('quantity'))
            line.quantity_unallocated = line.quantity - line.quantity_allocated

    @api.constrains('display_type', 'quantity', 'unit_price')
    def _check_display_type(self):
        for line in self:
            if line.display_type and (line.quantity or line.unit_price):
                raise ValidationError(self.env._(
                    "A heading or a note carries no quantity and no rate."))

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id and not self.name:
            self.name = self.product_id.display_name

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for line in self:
            text = (line.name or '').split('\n')[0][:60]
            line.display_name = "%s %s" % (line.code, text) if line.code else text

    def action_open_zones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Zone split of %s", self.display_name),
            'res_model': 'construction.boq.line.zone',
            'domain': [('line_id', '=', self.id)],
            'context': {'default_line_id': self.id},
            'view_mode': 'list',
        }
