# -*- coding: utf-8 -*-
"""Where a subcontract penalty goes when a certificate deducts one.

A penalty is decided on the certificate, not agreed on the contract, and it is
the same account for every subcontractor: so it is set once, per company.
"""
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    construction_penalty_account_id = fields.Many2one(
        'account.account', string="Subcontract Penalty Account",
        domain=[('account_type', 'not in', (
            'asset_receivable', 'liability_payable', 'asset_cash',
            'liability_credit_card', 'off_balance'))],
        help="Where the penalty a payment certificate deducts is credited on "
             "the subcontractor's bill. Needed only when a certificate has a "
             "penalty.")
    construction_subcontract_material_account_id = fields.Many2one(
        'account.account', string="Subcontract Materials Account",
        domain=[('account_type', 'not in', (
            'asset_receivable', 'liability_payable', 'asset_cash',
            'liability_credit_card', 'off_balance'))],
        help="Where the materials issued to a subcontractor, deducted on his "
             "payment certificate, are credited on his bill. It is the "
             "account the issues were debited to when they left the store "
             "(Materials recoverable from subcontractors). Needed only when "
             "a certificate deducts materials.")


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    construction_penalty_account_id = fields.Many2one(
        related='company_id.construction_penalty_account_id', readonly=False)
    construction_subcontract_material_account_id = fields.Many2one(
        related='company_id.construction_subcontract_material_account_id',
        readonly=False)
