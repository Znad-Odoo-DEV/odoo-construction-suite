# -*- coding: utf-8 -*-
"""A subcontract, put beside what the job was priced at.

A package is what gets let. Saying which one a contract covers is what turns
"is this quote a lot of money" into "is this quote under what we sold it for",
and the answer is a subtraction rather than an argument.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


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
                contract.margin_amount / contract.amount_sold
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

    # ------------------------------------------------------------------
    # approval checks against the bill
    # ------------------------------------------------------------------
    def _construction_boq_unlinked_check(self):
        """A contract that is not rate only must say which bill item each item buys."""
        self.ensure_one()
        if self.contract_type == 'rate_only':
            return
        missing = self.item_ids.filtered(
            lambda i: not i.boq_line_id and not i.outside_boq)
        if not missing:
            return
        names = [i.display_name or self.env._("(no description)")
                 for i in missing[:10]]
        text = "\n".join("- %s" % n for n in names)
        if len(missing) > 10:
            text += "\n" + self.env._("and %s more", len(missing) - 10)
        raise UserError(self.env._(
            "%(contract)s cannot be approved: every item needs a bill item, "
            "or must be ticked Outside BOQ.\n%(items)s",
            contract=self.display_name, items=text))

    def _construction_boq_value_figures(self):
        """The losing items and the totals of the items that have a bill item."""
        self.ensure_one()
        contract = self.sudo()
        linked = contract.item_ids.filtered('boq_line_id')
        losing = linked.filtered('is_losing')
        sold = sum(i.quantity * i.boq_unit_price for i in linked)
        cost = sum(i.quantity * i.unit_price for i in linked)
        margin = sum(linked.mapped('margin_amount'))
        return losing, sold, cost, margin

    def _construction_boq_value_summary(self, losing, sold, cost):
        self.ensure_one()
        lines = [
            self.env._("- %(item)s: contract rate %(rate)s, bill rate %(sold)s",
                       item=i.display_name, rate=i.unit_price,
                       sold=i.boq_unit_price)
            for i in losing[:10]]
        if len(losing) > 10:
            lines.append(self.env._("and %s more", len(losing) - 10))
        lines.append(self.env._(
            "Items with a bill item cost %(cost)s against %(sold)s sold.",
            cost=cost, sold=sold))
        return "\n".join(lines)

    def action_approve(self):
        over = {}
        for contract in self:
            contract._construction_boq_unlinked_check()
            losing, sold, cost, margin = contract._construction_boq_value_figures()
            if losing or margin < 0:
                over[contract] = (losing, sold, cost)
        if over and not self.env.user.has_group(
                'construction_subcontract.group_subcontract_manager'):
            for contract, (losing, sold, cost) in over.items():
                if contract.project_id.user_id != self.env.user:
                    raise UserError(self.env._(
                        "%(contract)s is above the bill and only the "
                        "project's manager or a subcontracts administrator "
                        "can approve it.\n%(figures)s",
                        contract=contract.display_name,
                        figures=contract._construction_boq_value_summary(
                            losing, sold, cost)))
        result = super().action_approve()
        for contract, (losing, sold, cost) in over.items():
            contract.message_post(body=self.env._(
                "%(user)s approved this contract above the bill value.\n"
                "%(figures)s", user=self.env.user.name,
                figures=contract._construction_boq_value_summary(losing, sold, cost)))
        return result
