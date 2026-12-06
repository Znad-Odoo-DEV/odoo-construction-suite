# -*- coding: utf-8 -*-
"""What an advance request is repaid in: its installments.

Each kind of line is its own model, with the fields its own kind of request
has and no others, so a quantity never means a number of bags on one and a
sum of money on another.
"""
from odoo import api, fields, models


class ConstructionRequestInstallment(models.Model):
    _name = 'construction.request.installment'
    _description = "Advance Repayment Installment"
    _order = 'request_id, due_date, id'

    request_id = fields.Many2one(
        'construction.request', string="Request", required=True,
        ondelete='cascade', index=True,
    )
    company_id = fields.Many2one(related='request_id.company_id', store=True)
    currency_id = fields.Many2one(related='request_id.currency_id')
    name = fields.Char(string="Installment", required=True)
    # A date rather than a month and a year in two selection fields, which
    # sort badly as text and cannot be compared to a payslip period without
    # being taken apart first.
    due_date = fields.Date(
        string="Due", required=True,
        help="The month this installment is deducted in. Held as the first of "
             "the month.",
    )
    amount = fields.Monetary(string="Amount", required=True)

    @api.depends('name', 'due_date')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s (%s)" % (
                rec.name or '', rec.due_date and rec.due_date.strftime('%b %Y') or '')
