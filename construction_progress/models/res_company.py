# -*- coding: utf-8 -*-
"""Where a client interim payment certificate puts what it holds back.

The retention the client keeps is still ours: an asset, a retention receivable,
not the customer's receivable account, or it would be chased as overdue the day
the invoice falls due. The advance the client paid up front is owed back in
work: a liability, customer advances, which each certificate draws down. Both
are the same accounts for every job of a company, so they are set once, per
company, in the Invoicing settings.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

RETENTION_ACCOUNT_TYPES = ('asset_current', 'asset_non_current')
ADVANCE_ACCOUNT_TYPES = ('liability_current', 'liability_non_current')
CONTRACT_ASSET_TYPE = 'asset_current'
CONTRACT_LIABILITY_TYPE = 'liability_current'


class ResCompany(models.Model):
    _inherit = 'res.company'

    construction_ipc_journal_id = fields.Many2one(
        'account.journal', string="Client Certificate Journal",
        check_company=True, domain=[('type', '=', 'sale')],
        help="The sales journal a client invoice raised from an approved "
             "measurement is entered in. Left empty, the company's first "
             "sales journal.")
    construction_retention_account_id = fields.Many2one(
        'account.account', string="Retention Receivable Account",
        check_company=True,
        domain=[('account_type', 'in', RETENTION_ACCOUNT_TYPES)],
        help="An asset account, not the customer's receivable: the retention "
             "the client holds back on each certificate, until it is "
             "released. Needed only on a job with retention.")
    construction_advance_account_id = fields.Many2one(
        'account.account', string="Customer Advances Account",
        check_company=True,
        domain=[('account_type', 'in', ADVANCE_ACCOUNT_TYPES)],
        help="A liability account: the advance the client paid, drawn down by "
             "each certificate. Needed only on a job with advance recovery.")
    # IFRS 15: what the month-end revenue accrual puts the gap between the
    # work done and the work billed on
    construction_contract_asset_account_id = fields.Many2one(
        'account.account', string="Contract Asset Account",
        check_company=True,
        domain=[('account_type', '=', CONTRACT_ASSET_TYPE)],
        help="A current asset account: the work done and approved but not "
             "billed yet at a month end, debited by the month-end revenue "
             "accrual (IFRS 15).")
    construction_contract_liability_account_id = fields.Many2one(
        'account.account', string="Contract Liability Account",
        check_company=True,
        domain=[('account_type', '=', CONTRACT_LIABILITY_TYPE)],
        help="A current liability account: what the client was billed ahead "
             "of the work done and approved at a month end, credited by the "
             "month-end revenue accrual (IFRS 15).")
    construction_accrual_journal_id = fields.Many2one(
        'account.journal', string="Revenue Accrual Journal",
        check_company=True, domain=[('type', '=', 'general')],
        help="The miscellaneous journal the month-end revenue accrual and its "
             "reversal are entered in. Until it is set, the accrual is "
             "refused.")

    @api.constrains('construction_retention_account_id', 'construction_advance_account_id')
    def _check_construction_ipc_accounts(self):
        """A domain on a field only filters a list; this is the rule."""
        for company in self:
            retention = company.construction_retention_account_id
            if retention and retention.account_type not in RETENTION_ACCOUNT_TYPES:
                raise ValidationError(self.env._(
                    "The retention account of %(company)s must be a current or "
                    "non-current asset account, not %(account)s.",
                    company=company.name, account=retention.display_name))
            advance = company.construction_advance_account_id
            if advance and advance.account_type not in ADVANCE_ACCOUNT_TYPES:
                raise ValidationError(self.env._(
                    "The customer advances account of %(company)s must be a "
                    "current or non-current liability account, not "
                    "%(account)s.",
                    company=company.name, account=advance.display_name))

    @api.constrains('construction_contract_asset_account_id',
                    'construction_contract_liability_account_id', 'construction_accrual_journal_id')
    def _check_construction_accrual_settings(self):
        for company in self:
            asset = company.construction_contract_asset_account_id
            if asset and asset.account_type != CONTRACT_ASSET_TYPE:
                raise ValidationError(self.env._(
                    "The contract asset account of %(company)s must be a "
                    "current asset account, not %(account)s.",
                    company=company.name, account=asset.display_name))
            liability = company.construction_contract_liability_account_id
            if liability and liability.account_type != CONTRACT_LIABILITY_TYPE:
                raise ValidationError(self.env._(
                    "The contract liability account of %(company)s must be a "
                    "current liability account, not %(account)s.",
                    company=company.name, account=liability.display_name))
            journal = company.construction_accrual_journal_id
            if journal and journal.type != 'general':
                raise ValidationError(self.env._(
                    "The revenue accrual journal of %(company)s must be a "
                    "miscellaneous journal, not %(journal)s.",
                    company=company.name, journal=journal.display_name))

    def _construction_accrual_journal(self, raise_if_missing=True):
        """The journal of the month-end revenue accrual, the one set in the
        settings. None is guessed: a company's first miscellaneous journal
        may well be its tax adjustments or its payroll, the wrong book for
        revenue."""
        self.ensure_one()
        journal = self.construction_accrual_journal_id
        if not journal and raise_if_missing:
            raise UserError(self.env._(
                "%s has no revenue accrual journal. Choose its miscellaneous "
                "journal in the Invoicing settings, under Month-end Revenue "
                "Accrual, before accruing revenue.", self.name))
        return journal


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    construction_ipc_journal_id = fields.Many2one(
        related='company_id.construction_ipc_journal_id', readonly=False)
    construction_retention_account_id = fields.Many2one(
        related='company_id.construction_retention_account_id', readonly=False)
    construction_advance_account_id = fields.Many2one(
        related='company_id.construction_advance_account_id', readonly=False)
    construction_contract_asset_account_id = fields.Many2one(
        related='company_id.construction_contract_asset_account_id', readonly=False)
    construction_contract_liability_account_id = fields.Many2one(
        related='company_id.construction_contract_liability_account_id', readonly=False)
    construction_accrual_journal_id = fields.Many2one(
        related='company_id.construction_accrual_journal_id', readonly=False)
