# -*- coding: utf-8 -*-
"""What a contract has certified is what its approved certificates say.

The subcontract module can only add up quantities done x prices, which is not
the figure the office reads off a contract: that is the sum of the
certificates' payable before deductions (grossed up when the contract is paid
on progress), over the approved ones, leaving out the one that draws the
advance, which is money handed over and not work done.

The same approved certificates say how much of the advance was paid and how
much of it came back, which is what a certificate may still recover, and how
much retention was held and released, which is what one may still release.
"""
from datetime import datetime

from odoo import api, fields, models
from odoo.tools import format_amount

# What the approved certificates of a contract add up to, per contract.
BALANCES = ('drawn', 'recovered', 'held', 'released')


class ConstructionSubcontract(models.Model):
    _inherit = 'construction.subcontract'

    certificate_ids = fields.One2many(
        'construction.request', 'contract_id', string="Certificates", readonly=True)

    @api.depends('certificate_ids.state', 'certificate_ids.certificate_payable',
                 'certificate_ids.certificate_line_ids.is_advance_payment',
                 'amount_untaxed', 'contract_type')
    def _compute_progress(self):
        done_by_contract = {}
        if self.ids:
            # one query for every contract on screen. Advance-drawing
            # certificates are told apart by a line flagged is_advance_payment.
            advance_lines = self.env['construction.request.certificate.line'].sudo()._read_group(
                [('contract_id', 'in', self.ids),
                 ('is_advance_payment', '=', True)],
                groupby=['request_id'])
            advance_ids = [request.id for (request,) in advance_lines]
            rows = self.env['construction.request'].sudo()._read_group(
                [('contract_id', 'in', self.ids), ('state', '=', 'approved'),
                 ('id', 'not in', advance_ids)],
                groupby=['contract_id'],
                aggregates=['certificate_payable:sum'])
            done_by_contract = {contract.id: total for contract, total in rows}
        for contract in self:
            done = done_by_contract.get(contract.id, 0.0)
            # A rate only contract has no total, so nothing is "left" of it and
            # no percentage of it is done; what was certified is the figure.
            rate_only = contract.contract_type == 'rate_only'
            contract.amount_certified = done
            contract.amount_remaining = (
                0.0 if rate_only else contract.amount_untaxed - done)
            contract.percent_certified = (
                100.0 * done / contract.amount_untaxed
                if contract.amount_untaxed and not rate_only else 0.0)

    # The advance to date, on the approved certificates. Not stored: every
    # approval moves it, and it is read on one contract at a time.
    advance_drawn = fields.Monetary(
        string="Advance Drawn", compute='_compute_certificate_balances',
        help="What the approved certificates drawing the advance paid. A "
             "contract none of whose certificates draws it was paid it "
             "outside them: then it is the Advance agreed here, and while "
             "that is not typed either the recovery is not capped.")
    advance_recovered = fields.Monetary(
        string="Advance Recovered", compute='_compute_certificate_balances',
        help="What the approved certificates took back of the advance.")
    advance_balance = fields.Monetary(
        string="Advance to Recover", compute='_compute_certificate_balances',
        help="Drawn less recovered: no certificate recovers more than this.")
    retention_held = fields.Monetary(
        string="Retention Held", compute='_compute_certificate_balances',
        help="What the approved certificates held back.")
    retention_released = fields.Monetary(
        string="Retention Released", compute='_compute_certificate_balances',
        help="What the approved certificates released of it.")
    retention_balance = fields.Monetary(
        string="Retention to Release", compute='_compute_certificate_balances',
        help="Held less released: no certificate releases more than this.")

    @api.depends('has_advance', 'advance_amount', 'certificate_ids.state',
                 'certificate_ids.certificate_payable',
                 'certificate_ids.certificate_advance_recovery',
                 'certificate_ids.certificate_retention',
                 'certificate_ids.certificate_line_ids.amount',
                 'certificate_ids.certificate_line_ids.is_advance_payment',
                 'certificate_ids.certificate_line_ids.is_retention_release')
    def _compute_certificate_balances(self):
        balances = self._construction_certificate_balances()
        for contract in self:
            balance = (balances.get(contract._origin.id)
                       or dict.fromkeys(BALANCES, 0.0))
            contract.advance_drawn = balance['drawn']
            contract.advance_recovered = balance['recovered']
            contract.advance_balance = balance['drawn'] - balance['recovered']
            contract.retention_held = balance['held']
            contract.retention_released = balance['released']
            contract.retention_balance = balance['held'] - balance['released']

    def _construction_close_blockers(self):
        """Certificates on their way, retention held, advance not recovered."""
        lines = super()._construction_close_blockers()
        waiting = self.env['construction.request'].sudo().search(
            [('contract_id', '=', self.id), ('type_code', '=', 'SPC'),
             ('state', 'not in', ('approved', 'cancelled'))])
        if waiting:
            lines.append(self.env._(
                "Certificates not approved: %s",
                ", ".join(waiting.mapped('display_name'))))
        balance = self._construction_certificate_balances().get(self.id)
        if balance:
            currency = self.currency_id
            retention = balance['held'] - balance['released']
            if not currency.is_zero(retention):
                lines.append(self.env._(
                    "Retention held and not released: %s",
                    format_amount(self.env, retention, currency)))
            advance = balance['drawn'] - balance['recovered']
            # an advance nobody typed or drew is not known to be open
            if (not currency.is_zero(advance)
                    and self._construction_advance_history()[self.id]['known']):
                lines.append(self.env._(
                    "Advance drawn and not recovered: %s",
                    format_amount(self.env, advance, currency)))
        return lines

    def _construction_certificate_balances(self):
        """{contract id: {'drawn', 'recovered', 'held', 'released'}}.

        The advance drawn and recovered (_construction_advance_history), the
        retention the approved certificates held back and what their release
        lines handed over of it. As the system, like the advance.
        """
        result = {}
        for contract_id, history in self._construction_advance_history().items():
            events = history['events']
            result[contract_id] = {
                'drawn': history['agreed'] + sum(event[2] for event in events),
                'recovered': sum(event[3] for event in events),
                'held': 0.0,
                'released': 0.0,
            }
        if not result:
            return result
        ids = list(result)
        for contract, held in self.env['construction.request'].sudo()._read_group(
                [('contract_id', 'in', ids), ('type_code', '=', 'SPC'),
                 ('state', '=', 'approved')],
                groupby=['contract_id'],
                aggregates=['certificate_retention:sum']):
            result[contract.id]['held'] = held
        for contract, released in self.env[
                'construction.request.certificate.line'].sudo()._read_group(
                [('contract_id', 'in', ids), ('state', '=', 'approved'),
                 ('is_retention_release', '=', True)],
                groupby=['contract_id'], aggregates=['amount:sum']):
            result[contract.id]['released'] = released
        return result

    def _construction_advance_history(self):
        """What moved each contract's advance, in the order it moved.

        {contract id: {'agreed': ..., 'known': ..., 'events': [(key,
        certificate id, drawn, recovered), ...]}}, one event per approved
        certificate in the order they were approved
        (construction.request._construction_approval_key).

        Drawn is the payable of an approved certificate drawing the advance:
        what its bill debits to the subcontractor's advance account. A
        contract none of whose certificates draws it, in any state but
        cancelled, had it paid outside them - before the system, or on a bill
        of its own - and 'agreed' is then the Advance agreed on the contract,
        there before any certificate. When that is not typed either, the
        advance is not 'known': nothing caps the recovery, as before, rather
        than every certificate of a contract imported from an earlier system
        suddenly recovering nothing. Recovered is what an approved
        certificate took back.

        As the system, because whoever reads one certificate is not always
        allowed to read the others of its contract, and the figure counts
        them all; in two queries for all the contracts asked about.
        """
        ids = [contract_id for contract_id in self._origin.ids if contract_id]
        result = {contract_id: {'agreed': 0.0, 'known': True, 'events': []}
                  for contract_id in ids}
        if not ids:
            return result
        drawing = self.env['construction.request.certificate.line'].sudo()._read_group(
            [('contract_id', 'in', ids), ('is_advance_payment', '=', True),
             ('state', '!=', 'cancelled')],
            groupby=['contract_id', 'request_id'])
        drawing_ids = {request.id for _contract, request in drawing}
        draws = {contract.id for contract, _request in drawing}
        approved = self.env['construction.request'].sudo().search_fetch(
            [('contract_id', 'in', ids), ('type_code', '=', 'SPC'),
             ('state', '=', 'approved')],
            ['contract_id', 'approval_date', 'certificate_payable',
             'certificate_advance_recovery'])
        for request in approved:
            draw = request.id in drawing_ids
            result[request.contract_id.id]['events'].append((
                (request.approval_date or datetime.min, request.id),
                request.id,
                request.certificate_payable if draw else 0.0,
                0.0 if draw else request.certificate_advance_recovery))
        for contract in self.browse(ids).sudo():
            history = result[contract.id]
            history['events'].sort()
            if contract.id not in draws and contract.has_advance:
                history['agreed'] = contract.advance_amount
                history['known'] = bool(contract.advance_amount)
        return result
