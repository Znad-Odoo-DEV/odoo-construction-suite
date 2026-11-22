# -*- coding: utf-8 -*-
"""A subcontract item, told which bill item it is buying.

The one number a commercial manager wants and no system here has ever been able
to give: what we sold this item for, what we are paying for it, and therefore
whether letting this package at this rate makes money.

The link is optional and always will be. Plenty of what a subcontractor is paid
for has no bill item behind it - attendance, a temporary works item, a supply
the main contract prices as a provisional sum - and forcing a match would only
teach people to point items at whatever was nearest.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionSubcontractItem(models.Model):
    _inherit = 'construction.subcontract.item'

    boq_line_id = fields.Many2one(
        'construction.boq.line', string="Bill Item", index=True, ondelete='set null',
        domain="[('project_id', '=', project_id), ('display_type', '=', False)]",
        help="The item on our own bill that this one is buying. Optional: "
             "attendance and temporary works have no bill item behind them.",
    )
    boq_id = fields.Many2one(related='boq_line_id.boq_id', store=True)
    work_type_id = fields.Many2one(
        related='boq_line_id.work_type_id', store=True, index=True,
    )
    boq_unit_price = fields.Monetary(
        related='boq_line_id.unit_price', string="Sold At",
    )
    boq_quantity = fields.Float(
        related='boq_line_id.quantity', string="Bill Quantity",
    )

    margin_unit = fields.Monetary(
        string="Margin per Unit", compute='_compute_margin', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_amount = fields.Monetary(
        string="Margin", compute='_compute_margin', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_percent = fields.Float(
        string="Margin %", compute='_compute_margin', store=True,
        groups='construction_project.group_project_manager',
    )
    is_losing = fields.Boolean(
        string="Bought Above the Bill", compute='_compute_margin', store=True,
        help="We are paying more for this item than we are being paid for it.",
    )

    @api.depends('boq_line_id.unit_price', 'unit_price', 'quantity')
    def _compute_margin(self):
        for item in self:
            sold = item.boq_line_id.unit_price
            item.margin_unit = sold - item.unit_price if item.boq_line_id else 0.0
            item.margin_amount = item.margin_unit * item.quantity
            item.margin_percent = (
                item.margin_unit / sold * 100.0 if sold else 0.0)
            item.is_losing = bool(item.boq_line_id) and item.margin_unit < 0

    @api.constrains('boq_line_id')
    def _check_same_project(self):
        for item in self:
            if (item.boq_line_id
                    and item.boq_line_id.project_id != item.project_id):
                raise ValidationError(self.env._(
                    "%(bill_item)s is on %(other)s, and this contract is on "
                    "%(project)s.",
                    bill_item=item.boq_line_id.display_name,
                    other=item.boq_line_id.project_id.display_name,
                    project=item.project_id.display_name))

    @api.onchange('boq_line_id')
    def _onchange_boq_line_id(self):
        """Take the description and quantity across, so the bill is not retyped.

        The rate is not taken across on purpose. It is what we are being paid,
        not what we are agreeing to pay, and copying it would put our own
        selling rate into a subcontract by default.
        """
        if not self.boq_line_id:
            return
        if not self.name:
            self.name = (self.boq_line_id.name or '').split('\n')[0][:120]
        if not self.reference:
            self.reference = self.boq_line_id.code
        if not self.quantity:
            self.quantity = self.boq_line_id.quantity
