# -*- coding: utf-8 -*-
"""A subcontract, put beside what the job was priced at.

A package is what gets let. Saying which one a contract covers is what turns
"is this quote a lot of money" into "is this quote under what we sold it for",
and the answer is a subtraction rather than an argument.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionSubcontract(models.Model):
    _inherit = 'construction.subcontract'

    package_id = fields.Many2one(
        'construction.boq.package', string="Work Package", index=True,
        ondelete='restrict',
        domain="[('project_id', '=', project_id)]",
        help="What of our own bill this contract is buying. Optional, but a "
             "contract that names one can be compared with what it was priced "
             "at without anybody adding anything up.",
    )
    amount_sold = fields.Monetary(
        string="Sold At", compute='_compute_margin', store=True,
        currency_field='currency_id',
        help="What the bill items behind these contract items come to.",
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
    item_losing_count = fields.Integer(
        string="Items Bought Above the Bill", compute='_compute_margin',
        store=True,
    )

    @api.depends('item_ids.margin_amount', 'item_ids.boq_line_id',
                 'item_ids.is_losing', 'item_ids.quantity',
                 'item_ids.boq_unit_price')
    def _compute_margin(self):
        for contract in self:
            matched = contract.item_ids.filtered('boq_line_id')
            contract.amount_sold = sum(
                item.quantity * item.boq_unit_price for item in matched)
            contract.margin_amount = sum(matched.mapped('margin_amount'))
            contract.margin_percent = (
                contract.margin_amount / contract.amount_sold * 100.0
                if contract.amount_sold else 0.0)
            contract.item_losing_count = len(
                contract.item_ids.filtered('is_losing'))

    @api.constrains('package_id')
    def _check_package_project(self):
        for contract in self:
            if (contract.package_id
                    and contract.package_id.project_id != contract.project_id):
                raise ValidationError(self.env._(
                    "%(package)s is not a package of %(project)s.",
                    package=contract.package_id.display_name,
                    project=contract.project_id.display_name))

    def action_open_package_items(self):
        """The bill items of the package, so a contract can be built from them."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Priced items of %s",
                               self.package_id.display_name),
            'res_model': 'construction.boq.line',
            'domain': [('id', 'in', self.package_id.line_ids.ids)],
            'view_mode': 'list,form',
        }
