# -*- coding: utf-8 -*-
"""The client invoice, told which measurement and which job it bills.

Three documents bill a job's client, and each is told what it is:

    an interim certificate      raised from an approved measurement
    the advance                 the contract's advance, a tax invoice
    a retention release         what the client held back, released

So the job can read off its own documents how much of the advance was invoiced
and recovered, and how much retention is held and released. A credit note made
by Odoo's own reversal is told the same, so it cancels out what it corrects.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date

CONSTRUCTION_INVOICE_KINDS = [
    ('ipc', "Interim Certificate"),
    ('advance', "Advance"),
    ('retention', "Retention Release"),
]


class AccountMove(models.Model):
    _inherit = 'account.move'

    # Only people who can read measurements see it: an accountant without the
    # progress applications would otherwise be refused the whole invoice.
    construction_progress_period_id = fields.Many2one(
        'construction.progress.period', string="Measurement", readonly=True,
        copy=False, index='btree_not_null', ondelete='restrict',
        groups='construction_project.group_project_reader',
        help="The approved measurement this client invoice bills.")
    construction_project_id = fields.Many2one(
        'project.project', string="Billed Project", readonly=True,
        copy=False, index='btree_not_null', ondelete='restrict',
        check_company=True,
        help="The construction job this client document bills: an interim "
             "certificate, the contract advance or a retention release, or "
             "the credit note that reverses one of them.")
    construction_invoice_kind = fields.Selection(
        CONSTRUCTION_INVOICE_KINDS, string="Client Document", readonly=True,
        copy=False,
        help="What this client document of the job is. A credit note made "
             "by reversing one carries the same, and cancels it out in the "
             "job's advance and retention figures.")
    construction_accrual_role = fields.Selection(
        [('accrual', "Revenue Accrual"),
         ('reversal', "Revenue Accrual Reversal")],
        string="Month-end Accrual", readonly=True, copy=False,
        help="The month-end revenue accrual of the construction jobs "
             "(IFRS 15), or its reversal on the first day of the next month.")
    construction_accrual_date = fields.Date(
        string="Accrual Date", readonly=True, copy=False,
        help="The month end the revenue accrual is made at.")

    def _construction_live(self):
        """The documents that still bill: not cancelled, and not cancelled
        out by posted credit notes.

        A tax invoice the client already has is corrected with a credit note,
        not cancelled. The credit notes are Odoo's own reversals of it, added
        up once posted: Odoo's Reversed payment state is not enough, as an
        invoice paid first stays Paid, and one whose credit note is reset to
        draft stays Reversed while the credit note no longer counts.
        """
        def live(move):
            if move.state == 'cancel':
                return False
            credited = sum(move.reversal_move_ids.filtered(
                lambda refund: refund.state == 'posted').mapped('amount_total'))
            return move.currency_id.compare_amounts(
                credited, move.amount_total) < 0
        return self.filtered(live)

    @api.constrains('construction_progress_period_id', 'state')
    def _check_construction_progress_period_once(self):
        """One live invoice per measurement, so no period is billed twice.

        Checked here as well as on the button, because a cancelled invoice can
        be reset to draft beside the one that replaced it, and a credit note
        can be cancelled or reset to draft after the measurement it cleared
        was invoiced again.
        """
        moves = self.sudo()
        periods = (moves | moves.reversed_entry_id).construction_progress_period_id
        if not periods:
            return
        invoices = moves.search([
            ('construction_progress_period_id', 'in', periods.ids),
            ('move_type', '=', 'out_invoice'),
            ('state', '!=', 'cancel'),
        ])._construction_live()
        by_period = invoices.grouped('construction_progress_period_id')
        twice = periods.filtered(
            lambda period: len(by_period.get(period, ())) > 1)
        if twice:
            raise ValidationError(self.env._(
                "%s already has a client invoice. Cancel it, or reverse it "
                "with a credit note, before invoicing the measurement again.",
                ", ".join(twice.mapped('display_name'))))

    @api.constrains('construction_accrual_role', 'construction_accrual_date', 'state')
    def _check_construction_accrual_once(self):
        """One live revenue accrual per company and month end.

        Checked here as well as in the window, because a cancelled accrual
        can be reset to draft beside the one that replaced it."""
        accruals = self.filtered(
            lambda move: move.construction_accrual_role == 'accrual'
            and move.state != 'cancel')
        if not accruals:
            return
        groups = self.sudo()._read_group(
            [('construction_accrual_role', '=', 'accrual'), ('state', '!=', 'cancel'),
             ('company_id', 'in', accruals.company_id.ids),
             ('construction_accrual_date', 'in', accruals.mapped('construction_accrual_date'))],
            ['company_id', 'construction_accrual_date:day'], ['__count'])
        twice = [(company, day) for company, day, count in groups if count > 1]
        if twice:
            raise ValidationError(self.env._(
                "The revenue of %(company)s is already accrued to %(date)s. "
                "Cancel that accrual before making another.",
                company=twice[0][0].name,
                date=format_date(self.env, twice[0][1])))

    def _reverse_moves(self, default_values_list=None, cancel=False):
        """A credit note of a client document of the job is told what it
        reverses, so the job's figures net it out."""
        if not default_values_list:
            default_values_list = [{} for _move in self]
        for move, default_values in zip(self, default_values_list):
            if move.construction_invoice_kind:
                default_values.setdefault(
                    'construction_project_id', move.construction_project_id.id)
                default_values.setdefault(
                    'construction_invoice_kind', move.construction_invoice_kind)
        return super()._reverse_moves(default_values_list, cancel=cancel)
