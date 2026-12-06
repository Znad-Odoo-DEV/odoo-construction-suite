# -*- coding: utf-8 -*-
"""A payment certificate: what a subcontractor claims this month, against what.

The shape is the one the site works in:

    the certificate  - a request of type SPC, on a contract
      a line         - one item of the bill of quantities
        a claim      - so much of one sector of that item

A claim is entered once and everything else is added up from it, including
what the subcontract module could not answer on its own: how much of a sector
has been certified.

The retention and the advance recovery come off the certificate at the rates the
contract was agreed at, rather than being worked out on a calculator and typed
into a field called Net Payable. The recovery stops at the advance: never more
than what the approved certificates drew, less what the approved ones took
back, so the subcontractor's advance account is never taken past nothing.

Retention released is a line of its own, flagged as such: the money held back
on earlier certificates being handed over, not work done, and never more than
the contract's approved certificates still hold. It is left out of
the work done, nothing is retained or recovered on it and it is not grossed up
- the advance rule - and it is added to the sub total, so the VAT falls on it
when it is paid, as it fell on the work less the retention when that was.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_amount
from odoo.tools.misc import formatLang

from odoo.addons.construction_requests.models.construction_request import (
    _FLOW_KEY, _FLOW_TOKEN)

# A certificate's lines and claims are the work certified: they change while
# the certificate is being written (or after it was sent back), never while it
# is in review or once it is approved, whatever the access rights say.
_EDITABLE_STATES = ('draft', 'rejected')


class CertificateLockMixin(models.AbstractModel):
    _name = 'construction.certificate.lock.mixin'
    _description = "Lock of a payment certificate's lines"

    def _construction_lock_requests(self):
        """The certificates these records belong to."""
        raise NotImplementedError

    def _construction_check_editable(self, requests):
        """Refuse a change to the work of a certificate that has been sent.

        The system (sudo, a button of the request's own flow) is not asked:
        billing a certificate or receiving its work writes on lines of an
        approved certificate.
        """
        if self.env.su or self.env.context.get(_FLOW_KEY) == _FLOW_TOKEN:
            return
        locked = requests.filtered(lambda r: r.state not in _EDITABLE_STATES)
        if locked:
            raise UserError(self.env._(
                "%s has been submitted: its lines and sector claims can no "
                "longer be changed. Return it to draft first.",
                ", ".join(locked.mapped('display_name'))))

    @api.model_create_multi
    def create(self, vals_list):
        self._construction_check_editable(self._construction_create_requests(vals_list))
        return super().create(vals_list)

    def write(self, vals):
        self._construction_check_editable(self._construction_lock_requests())
        return super().write(vals)

    def unlink(self):
        self._construction_check_editable(self._construction_lock_requests())
        return super().unlink()

# The money of a certificate, all worked out by _compute_certificate.
FIGURES = ('certificate_gross', 'certificate_payable', 'certificate_retention',
           'certificate_advance_recovery', 'certificate_subtotal',
           'certificate_vat', 'certificate_net')


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    # The tax invoice belongs in the chatter as well as in its field: it is
    # the document an accountant asks for by name, months after the
    # certificate was paid.
    def _visible_files(self):
        return super()._visible_files() + ('tax_invoice',)

    contract_id = fields.Many2one(
        'construction.subcontract', string="Contract", index=True, tracking=True,
        domain="[('project_id', '=?', project_id), "
               "('state', 'in', ('approved', 'running'))]",
        help="The subcontract this certificate is claimed against.",
    )
    partner_id = fields.Many2one(
        related='contract_id.partner_id', string="Subcontractor", store=True)
    contract_scope = fields.Char(
        related='contract_id.scope_description', string="Scope")
    contract_reference = fields.Char(
        related='contract_id.name', string="Contract Ref.")
    certificate_line_ids = fields.One2many(
        'construction.request.certificate.line', 'request_id', string="Certificate",
        copy=True,
    )

    # Read through the project, never copied, so correcting a consultant's
    # mailbox is done once, on the project.
    consultant_email = fields.Char(
        related='project_id.construction_consultant_email',
        string="Consultant (Site)", readonly=True)
    consultant_re_email = fields.Char(
        related='project_id.construction_consultant_re_email',
        string="Consultant (RE)", readonly=True)

    # The date the certificate carries: a certificate without a date on it is
    # not a document a consultant will stamp.
    certificate_date = fields.Date(
        string="Certificate Date", tracking=True,
        help="The date printed on the certificate. Defaults to the day it is "
             "submitted when nobody sets it.")

    # The subcontractor's own tax invoice, which arrives with the certificate
    # and is what the accounts department is eventually handed.
    invoice_ref = fields.Char(string="Invoice Ref. No.")
    tax_invoice = fields.Binary(string="Tax Invoice", attachment=True)
    tax_invoice_filename = fields.Char(string="Tax Invoice Filename")
    tax_invoice_date = fields.Date(string="Tax Invoice Date")
    certificate_notes = fields.Text(string="Notes and Remarks")

    # ------------------------------------------------------------------
    # the money on a certificate, all of it worked out
    # ------------------------------------------------------------------
    certificate_gross = fields.Monetary(
        string="Work Done", compute='_compute_certificate', store=True)
    # What a contract paid on progress is really worth before anything comes
    # off: the work done is only the share of it the contract pays now, so the
    # advance is recovered, and the subtotal starts, from the whole. Equal to
    # the work done for every other contract.
    certificate_payable = fields.Monetary(
        string="Payable Before Deductions", compute='_compute_certificate',
        store=True,
        help="For a contract paid on progress, the certified work done "
             "grossed up by the contract's progress %: what the advance "
             "recovery and the subtotal start from. The retention stays on "
             "the work done.")
    certificate_retention = fields.Monetary(
        string="Retention", compute='_compute_certificate', store=True)
    certificate_advance_recovery = fields.Monetary(
        string="Advance Recovered", compute='_compute_certificate', store=True,
        help="The contract's recovery % of the payable before deductions, "
             "and never more than is left of the advance: what the "
             "certificates approved before this one drew, less what they "
             "recovered.")
    # Some old certificates were certified under a slightly different rule, and
    # the subcontractor's tax invoice and the bill posted from it agree with
    # the figures certified then, not with today's arithmetic. A locked
    # certificate keeps the money it was certified at: nothing below changes
    # it, whatever is edited on the certificate or its contract. Unlocking it
    # works the figures out again.
    #
    # Approving locks it too: an approved certificate is signed, billed and
    # paid on its figures, and a contract's terms edited later - an advance
    # typed in, a rate corrected - must not move them away from its bill. A
    # certificate taken back to draft is unlocked and worked out again.
    certificate_locked = fields.Boolean(
        string="Figures as Certified", copy=False, tracking=False,
        help="The money of this certificate is the figure certified at the "
             "time and is no longer recomputed.")
    # A penalty is a decision somebody makes on the certificate, not a rate on
    # the contract, so it is entered here - with the reason, because a
    # deduction a subcontractor cannot see the reason for is a phone call.
    has_penalty = fields.Boolean(string="Penalty")
    certificate_penalty = fields.Monetary(string="Penalty Amount")
    penalty_reason = fields.Char(string="Penalty Reason")

    # Materials the company issued from a site store to this subcontractor:
    # they are his to pay for, so they come off the certificate next to the
    # penalty. Worked out from the done issues of the contract until the
    # certificate is approved, and from then on it is the figure approved: the
    # issues counted are linked to the certificate so no other one counts them
    # again, and a later correction to a picking never changes a certificate
    # already signed.
    certificate_materials = fields.Monetary(
        string="Materials Issued", compute='_compute_certificate_materials',
        store=True,
        help="The cost of the materials issued to the subcontractor from the "
             "company's stores up to the certificate date, less what he "
             "returned, that no earlier certificate deducted. It is deducted "
             "from the sub total, with its VAT.")

    # Not stored: it is the sum of the release lines and nothing else, and a
    # new stored figure would be worked out again on every certificate when
    # the module is updated - writing the tracked Net Payable of certificates
    # long paid.
    certificate_retention_release = fields.Monetary(
        string="Retention Released",
        compute='_compute_certificate_retention_release',
        help="Retention held on earlier certificates and released by this "
             "one: added to the sub total, with its VAT.")

    certificate_subtotal = fields.Monetary(
        string="Sub Total", compute='_compute_certificate', store=True)
    certificate_vat = fields.Monetary(
        string="VAT", compute='_compute_certificate', store=True)
    certificate_net = fields.Monetary(
        string="Net Payable", compute='_compute_certificate', store=True,
        tracking=True)

    @api.depends('certificate_line_ids.amount',
                 'certificate_line_ids.is_retention_release')
    def _compute_certificate_retention_release(self):
        for request in self:
            request.certificate_retention_release = sum(
                request.certificate_line_ids.filtered(
                    'is_retention_release').mapped('amount'))

    @api.depends('certificate_line_ids.amount',
                 'certificate_line_ids.is_advance_payment',
                 'certificate_line_ids.is_retention_release',
                 'contract_id.has_retention',
                 'contract_id.retention_percent', 'contract_id.has_advance',
                 'contract_id.advance_recovery_percent',
                 'contract_id.advance_amount',
                 'contract_id.vat_applicable', 'contract_id.vat_percent',
                 'contract_id.on_progressive', 'contract_id.progressive_percent',
                 'has_penalty', 'certificate_penalty', 'certificate_locked',
                 'certificate_materials', 'state', 'approval_date')
    def _compute_certificate(self):
        """The same order the certificates have always been read in.

        Work done (grossed up when the contract is paid on progress), less the
        retention, less the advance recovery, less any penalty, less the
        materials issued to the subcontractor, plus any retention released -
        that is the sub total - and the VAT on top of it. Every one of these is
        computed, never typed.

        A locked certificate is left as it stands.

        The advance recovered is capped at what is left of the advance: what
        the certificates approved before this one drew, less what they took
        back (_construction_advance_left). A certificate cannot recover money that was
        never paid, or was paid back already. Approved ones are worked out in
        the order they were approved, so a certificate approved later changes
        what is left for the next one, never what an earlier one recovered.
        The state is a dependency for that reason: a certificate takes the
        figure again as it moves, and last when it is approved.
        """
        history = self.contract_id._construction_advance_history()
        # what this computation gives each certificate, for the ones approved
        # after it to count
        recovered_now = {}

        def approval_order(request):
            if request.id and request.state == 'approved':
                return (0, request._construction_approval_key())
            return (1, (datetime.min, 0))

        for request in sorted(self, key=approval_order):
            if request.certificate_locked:
                request._keep_certified_figures()
                continue
            # Retention released is not work done: it stays out of the work,
            # and of everything worked out from it, and is added back below.
            released = request.certificate_line_ids.filtered(
                'is_retention_release')
            work = request.certificate_line_ids - released
            gross = sum(work.mapped('amount'))
            release = sum(released.mapped('amount'))
            contract = request.contract_id
            # A certificate drawing the advance has nothing held back and
            # nothing recovered. The money is being handed over, not earned:
            # retaining ten per cent of an advance, and recovering the advance
            # out of itself, are both the same money twice.
            drawing_advance = any(work.mapped('is_advance_payment'))
            retention = (gross * contract.retention_percent / 100.0
                         if contract.has_retention and not drawing_advance
                         else 0.0)
            # A contract paid on progress pays a share of the work, and the
            # subcontractor's tax invoice is raised on the whole: the work
            # done divided by that share. A share of 0 or of 1 (or more)
            # means no reduction, as it does for every other contract.
            # A certificate drawing the advance is money handed over, not
            # work paid in part, so it is never grossed up.
            payable = (gross / contract.progressive_percent
                       if contract.on_progressive and not drawing_advance
                       and 0.0 < contract.progressive_percent < 1.0
                       else gross)
            advance = (payable * contract.advance_recovery_percent / 100.0
                       if contract.has_advance and not drawing_advance
                       else 0.0)
            left = (request._construction_advance_left(history, recovered_now)
                    if advance else None)
            if left is not None:
                advance = max(0.0, min(advance, left))
            recovered_now[request.id] = advance
            penalty = request.certificate_penalty if request.has_penalty else 0.0
            materials = request.certificate_materials
            subtotal = (payable - retention - advance - penalty - materials
                        + release)
            vat = (subtotal * contract.vat_percent / 100.0
                   if contract.vat_applicable else 0.0)
            request.certificate_gross = gross
            request.certificate_payable = payable
            request.certificate_retention = retention
            request.certificate_advance_recovery = advance
            request.certificate_subtotal = subtotal
            request.certificate_vat = vat
            request.certificate_net = subtotal + vat

    def _construction_print_date(self):
        """The date a certificate is placed by on the printed certificate."""
        self.ensure_one()
        return self.certificate_date or (
            self.date_request.date() if self.date_request else date.min)

    def _construction_print_figures(self):
        """Previous / this / to date, for the printed certificate.

        Previous is the approved certificates of the same contract that come
        before this one: an earlier date, or the same date and a lower id.
        Draft, rejected and cancelled ones never count, and neither does a
        later one, so an old certificate reprints with its figures as they
        stood. Quantities are the lines' quantities times their billed
        percentage, in the unit the item is priced in - the unit of the
        contract quantity and of the rate, not the pieces a sector may be
        counted in; amounts are the lines' own amounts, so a rate that
        changed between certificates stays as it was certified.
        """
        self.ensure_one()
        contract = self.contract_id
        key = (self._construction_print_date(), self.id or 0)
        # one search; the figures of the others are read from it, no more
        # queries per line. sudo only to read the earlier certificates.
        earlier = self.env['construction.request'].sudo().search([
            ('contract_id', '=', contract.id), ('state', '=', 'approved'),
            ('type_code', '=', 'SPC'), ('id', '!=', self.id or 0),
        ]).filtered(lambda r: (r._construction_print_date(), r.id) < key
                    ) if contract else self.browse()

        def kind(line):
            return ('advance' if line.is_advance_payment
                    else 'release' if line.is_retention_release else 'work')

        rows = {}

        def row(line):
            rkey = (line.item_id.id, kind(line))
            return rows.setdefault(rkey, {
                'item': line.item_id, 'kind': kind(line), 'line': line,
                'lines': line.browse(), 'name': line.name or line.item_id.name,
                'prev_qty': 0.0, 'this_qty': 0.0,
                'prev_amount': 0.0, 'this_amount': 0.0})

        for request in earlier:
            for line in request.certificate_line_ids:
                data = row(line)
                data['prev_amount'] += line.amount
                if data['kind'] == 'work':
                    data['prev_qty'] += line.quantity * line.billed_percent / 100.0
        for line in self.certificate_line_ids:
            data = row(line)
            data['line'] = line
            data['name'] = line.name or line.item_id.name
            data['lines'] |= line
            data['this_amount'] += line.amount
            if data['kind'] == 'work':
                data['this_qty'] += line.quantity * line.billed_percent / 100.0
        rate_only = contract.contract_type == 'rate_only'
        result = sorted(
            rows.values(),
            key=lambda d: (d['item'].sequence, d['item'].id,
                           ('work', 'advance', 'release').index(d['kind'])))
        for data in result:
            money = data['kind'] != 'work'
            data['to_qty'] = data['prev_qty'] + data['this_qty']
            data['to_amount'] = data['prev_amount'] + data['this_amount']
            data['contract_qty'] = (
                None if money or rate_only else data['item'].quantity)
            data['show_qty'] = not money
            percents = set(data['lines'].mapped('billed_percent'))
            data['percent'] = percents.pop() if len(percents) == 1 else None
        show_percent = any(
            line.billed_percent != 100.0 for line in self.certificate_line_ids
            if not line.is_advance_payment and not line.is_retention_release)

        def total(label, field, sign=1, note='', always=False):
            prev = sign * sum(earlier.mapped(field))
            this = sign * self[field]
            return {'label': label, 'note': note, 'always': always,
                    'previous': prev, 'this': this, 'to_date': prev + this}

        penalty_note = self.penalty_reason or '' if self.has_penalty else ''
        totals = [
            total("Work Done", 'certificate_gross', always=True),
            total("Payable Before Deductions", 'certificate_payable',
                  note="(paid on progress, %s%%)" % round(
                      contract.progressive_percent * 100, 2)
                  if contract.on_progressive else ''),
            total("Less Retention", 'certificate_retention', -1,
                  "(%s%%)" % contract.retention_percent),
            total("Less Advance Recovered", 'certificate_advance_recovery',
                  -1, "(%s%%)" % contract.advance_recovery_percent),
            total("Less Penalty", 'certificate_penalty', -1, penalty_note),
            total("Less Materials Issued", 'certificate_materials', -1),
            total("Add Retention Released", 'certificate_retention_release'),
            total("Sub Total", 'certificate_subtotal', always=True),
            total("VAT", 'certificate_vat',
                  note="(%s%%)" % contract.vat_percent),
            total("NET PAYABLE", 'certificate_net', always=True),
        ]
        gross = totals[0]
        payable = totals[1]
        penalty = totals[4]
        # a penalty only counts on a certificate that has one switched on
        penalty['previous'] = -sum(
            earlier.filtered('has_penalty').mapped('certificate_penalty'))
        penalty['this'] = (
            -self.certificate_penalty if self.has_penalty else 0.0)
        penalty['to_date'] = penalty['previous'] + penalty['this']
        shown = [
            t for t in totals
            if t['always'] or any(t[c] for c in ('previous', 'this', 'to_date'))]
        if payable in shown and all(
                abs(payable[c] - gross[c]) < 0.005
                for c in ('previous', 'this', 'to_date')):
            shown.remove(payable)
        for t in shown:
            t['strong'] = t['label'] in ("Sub Total", "NET PAYABLE")

        def work_value(request):
            # The work a certificate certified, at the contract's rates: the
            # lines' amounts (quantity x rate x billed %). The advance drawn
            # and the retention released are money, not work. A contract paid
            # on progress is not grossed up here: its lines already carry the
            # work's value (SC021: 24.47 of 46 doors at 7,080 = 173,283), the
            # gross up is only what its tax invoice is raised on.
            return sum(request.certificate_line_ids.filtered(
                lambda l: not l.is_advance_payment
                and not l.is_retention_release).mapped('amount'))

        done = sum(work_value(r) for r in earlier) + work_value(self)
        return {
            'rows': result,
            'show_percent': show_percent,
            'totals': shown,
            'contract_amount': None if rate_only else contract.amount_untaxed,
            'balance': (None if rate_only
                        else contract.amount_untaxed - done),
        }

    def _construction_approval_key(self):
        """Where an approved certificate stands among its contract's.

        By approval date, then by number for the ones approved together or
        imported without a date.
        """
        return (self.approval_date or datetime.min, self._origin.id or 0)

    def _construction_advance_left(self, history, recovered_now):
        """What is left of the contract's advance for this one to recover.

        What was paid outside the certificates, plus what the certificates
        approved before this one drew, less what they recovered: every
        approved certificate for one still on its way, those approved earlier
        for one that is approved. A recovery worked out in the same
        computation counts as it now stands. None when the advance is not
        known (no certificate draws it and no Advance is typed on the
        contract): then nothing caps the recovery.
        """
        contract = history.get(self.contract_id._origin.id)
        if not contract or not contract['known']:
            return None
        me = self._origin.id
        until = (self._construction_approval_key()
                 if me and self.state == 'approved' else None)
        left = contract['agreed']
        for key, request_id, drawn, recovered in contract['events']:
            if request_id == me:
                continue
            if until is not None and key >= until:
                break
            left += drawn - recovered_now.get(request_id, recovered)
        return left

    # ------------------------------------------------------------------
    # materials issued to the subcontractor
    # ------------------------------------------------------------------
    @api.depends('contract_id', 'certificate_date', 'state',
                 'certificate_locked')
    def _compute_certificate_materials(self):
        """Value of the issues to the contract not yet deducted anywhere.

        A locked or approved certificate keeps the figure it has: approving
        works it out one last time (see action_approve) and links the issues
        it counted. Read in one search for every record of the call.
        """
        frozen = self.filtered(
            lambda r: r.id and (r.certificate_locked or r.state == 'approved'))
        stored = {}
        if frozen:
            frozen.flush_recordset(['certificate_materials'])
            self.env.cr.execute(
                "SELECT id, certificate_materials FROM construction_request "
                "WHERE id IN %s", [tuple(frozen.ids)])
            stored = dict(self.env.cr.fetchall())
        values = (self - frozen)._construction_materials_values()
        for request in self:
            key = request._origin.id or request.id
            request.certificate_materials = (
                (stored.get(request.id) or 0.0) if request in frozen
                else values.get(key, 0.0))

    def _construction_materials_moves(self):
        """The done issue moves each certificate would deduct, by its id.

        Moves of the certificate's own company and contract only, up to its
        date (today when it has none yet), that no other certificate has
        deducted. Returns of an issue carry the contract of the issue and are
        in the set: they are taken off in the value.
        """
        result = {}
        requests = self.filtered(
            lambda r: r.type_code == 'SPC' and r.contract_id and r.company_id)
        if not requests:
            return result
        today = fields.Date.context_today(self)
        ids = [r._origin.id or r.id for r in requests]
        # As the system: whoever certifies is not always allowed to read
        # stock. Narrowed by the contract and the company.
        moves = self.env['stock.move'].sudo().search([
            ('state', '=', 'done'),
            ('picking_id.construction_subcontract_id', 'in', requests.contract_id.ids),
            ('company_id', 'in', requests.company_id.ids),
            '|', ('construction_certificate_id', '=', False),
            ('construction_certificate_id', 'in', [i for i in ids if i]),
        ])
        by_contract = defaultdict(list)
        for move in moves:
            by_contract[move.picking_id.construction_subcontract_id.id].append(move)
        for request in requests:
            key = request._origin.id or request.id
            until = fields.Datetime.to_datetime(
                request.certificate_date or today) + timedelta(days=1)
            found = self.env['stock.move']
            for move in by_contract.get(request.contract_id.id, []):
                if (move.company_id == request.company_id
                        and move.picking_id.date_done
                        and move.picking_id.date_done < until
                        and move.construction_certificate_id.id in (False, key)):
                    found |= move
            result[key] = found
        return result

    def _construction_materials_values(self):
        """{certificate id: what its issues cost, returns taken off}."""
        values = {}
        for key, moves in self._construction_materials_moves().items():
            # Odoo 20 signs a move's value: an issue (outgoing) is
            # negative, a return (incoming) positive; the cost is its opposite.
            values[key] = sum(
                -move.value if move.is_out or move.is_in else 0.0
                for move in moves)
        return values

    def action_refresh_materials(self):
        """Count the issues made since the certificate was last worked out."""
        for request in self.filtered(
                lambda r: r.state not in ('approved', 'cancelled')
                and not r.certificate_locked):
            request._compute_certificate_materials()
        return True

    def action_approve(self):
        """Work the materials out one last time, then approve.

        The figure is what the issues of the day come to; once approved it
        stays, and the issues are linked to the certificate (_on_approved).
        Approving also works the money out again (the state is one of its
        dependencies), so the advance recovered counts every certificate
        approved until then, and then locks it: an approved certificate keeps
        the money it was approved and billed at. A release of more retention than the contract
        still holds is refused (_construction_check_retention_release), and so is a
        certificate taking a sector past its quantity, unless the project's
        manager or a subcontracts administrator approves it
        (_construction_over_claims), which the chatter then records.
        """
        to_approve = self.filtered(
            lambda r: r.type_code == 'SPC' and r.state == 'to_approve')
        for request in to_approve:
            request._construction_check_contract_running()
        over = to_approve._construction_over_claims()
        for request, lines in over.items():
            if not request._construction_may_approve_over_claimed():
                raise UserError(self.env._(
                    "%(certificate)s claims more than its sectors were agreed "
                    "at, counting the certificates approved before it. Only "
                    "the project's manager or a subcontracts administrator "
                    "can approve it:\n%(sectors)s",
                    certificate=request.display_name,
                    sectors="\n".join(lines)))
        over_ceiling = to_approve._construction_over_ceiling()
        for request, text in over_ceiling.items():
            if not request._construction_may_approve_over_claimed():
                raise UserError(self.env._(
                    "%(certificate)s takes the contract past its agreed "
                    "ceiling. Only the project's manager or a subcontracts "
                    "administrator can approve it:\n%(figures)s",
                    certificate=request.display_name, figures=text))
        off_rate = to_approve._construction_off_contract_rates()
        for request, lines in off_rate.items():
            if not request._construction_may_approve_over_claimed():
                raise UserError(self.env._(
                    "%(certificate)s has lines at a rate other than their "
                    "contract item's. Only the project's manager or a "
                    "subcontracts administrator can approve it:\n%(lines)s",
                    certificate=request.display_name,
                    lines="\n".join(lines)))
        to_approve._construction_check_retention_release()
        spc = to_approve.filtered(lambda r: not r.certificate_locked)
        for request in spc:
            request.certificate_materials = request._construction_materials_values().get(
                request.id, 0.0)
        result = super().action_approve()
        # The figures as approved, worked out now with the approval itself
        # counted, then locked: from here they are the certificate's money.
        approved = spc.filtered(lambda r: r.state == 'approved')
        if approved:
            approved.flush_recordset(list(FIGURES))
            approved.write({'certificate_locked': True})
        # Accepted past the agreed quantity: who did it and on what stays on
        # the certificate, as on a measurement submitted past the bill.
        for request, lines in over.items():
            request.message_post(body=Markup("<p>%s</p><ul>%s</ul>") % (
                self.env._("Approved past the sector quantity by %s:",
                           self.env.user.name),
                Markup().join(Markup("<li>%s</li>") % line for line in lines)))
        for request, lines in off_rate.items():
            request.message_post(body=Markup("<p>%s</p><ul>%s</ul>") % (
                self.env._("Approved at rates other than the contract's by "
                           "%s:", self.env.user.name),
                Markup().join(Markup("<li>%s</li>") % line for line in lines)))
        for request, text in over_ceiling.items():
            request.message_post(body=Markup("<p>%s</p><p>%s</p>") % (
                self.env._("Approved past the contract ceiling by %s:",
                           self.env.user.name), text))
        return result

    def _construction_check_contract_running(self):
        """A certificate is claimed against a contract that is approved or
        in progress: not a draft, a closed or a cancelled one."""
        self.ensure_one()
        contract = self.contract_id
        if contract and contract.state not in ('approved', 'running'):
            state = dict(contract._fields['state']._description_selection(
                self.env))[contract.state]
            raise UserError(self.env._(
                "%(certificate)s is claimed against %(contract)s, which is "
                "%(state)s. A payment certificate is submitted and approved "
                "only on an approved or running contract.",
                certificate=self.display_name,
                contract=contract.display_name, state=state))

    def _construction_off_contract_rates(self):
        """{certificate: lines} for each one with a line whose rate differs
        from its contract item's, as "item: certified rate, contract rate".

        Retention release lines and lines without an item are not checked.
        """
        result = {}
        for request in self:
            lines = []
            for line in request.certificate_line_ids:
                if line.is_retention_release or not line.item_id:
                    continue
                if request.currency_id.compare_amounts(
                        line.unit_price, line.item_id.unit_price):
                    lines.append(self.env._(
                        "%(item)s: certified at %(certified)s, contract "
                        "rate %(contract)s",
                        item=line.item_id.display_name,
                        certified=request._construction_format_money(line.unit_price),
                        contract=request._construction_format_money(
                            line.item_id.unit_price)))
            if lines:
                result[request] = lines
        return result

    def _construction_over_ceiling(self):
        """{certificate: figures} for each one taking a rate only contract
        past its agreed ceiling.

        What is certified is the work done (certificate_gross: the lines
        without the retention released, before any deduction) of the
        contract's approved certificates plus this one; certificates in this
        call count against one another in order. No ceiling, or a contract
        that is not rate only, is no check.
        """
        requests = self.filtered(
            lambda r: r.type_code == 'SPC' and r.contract_id
            and r.contract_id.contract_type == 'rate_only'
            and r.contract_id.ceiling_amount > 0)
        if not requests:
            return {}
        requests.flush_recordset(['certificate_gross', 'state', 'contract_id'])
        done = defaultdict(float)
        for contract, amount in self.env['construction.request'].sudo()._read_group(
                [('contract_id', 'in', requests.contract_id.ids),
                 ('state', '=', 'approved'), ('id', 'not in', requests.ids)],
                groupby=['contract_id'], aggregates=['certificate_gross:sum']):
            done[contract] = amount
        result = {}
        for request in requests.sorted('id'):
            contract = request.contract_id
            before = done[contract]
            done[contract] += request.certificate_gross
            if done[contract] > contract.ceiling_amount + 0.001:
                result[request] = self.env._(
                    "%(contract)s: %(this)s on this certificate, %(before)s "
                    "approved before, %(ceiling)s agreed ceiling",
                    contract=contract.display_name,
                    this=formatLang(self.env, request.certificate_gross,
                                    currency_obj=request.currency_id),
                    before=formatLang(self.env, before,
                                      currency_obj=request.currency_id),
                    ceiling=formatLang(self.env, contract.ceiling_amount,
                                       currency_obj=contract.currency_id))
        return result

    def _construction_over_claims(self):
        """{certificate: one line per sector it takes past its quantity}.

        Counted the way a sector counts what is certified - each claim by its
        billed share - over the approved certificates and this one: another
        certificate still in review is not yet anything the subcontractor is
        owed, though it paints the claim red. Certificates approved together
        count against one another. A rate only contract has no quantity to
        run past. As the system: the approved claims of every requester count.
        """
        Claim = self.env['construction.request.certificate.claim'].sudo()
        claims = Claim.search([('request_id', 'in', self.ids)])
        sectors = claims.sector_id.filtered(
            lambda s: s.contract_id.contract_type != 'rate_only')
        if not sectors:
            return {}
        done = defaultdict(float)
        for sector, quantity in Claim._read_group(
                [('sector_id', 'in', sectors.ids), ('state', '=', 'approved'),
                 ('request_id', 'not in', self.ids)],
                groupby=['sector_id'], aggregates=['quantity_billed:sum']):
            done[sector] = quantity
        by_request = defaultdict(lambda: defaultdict(float))
        for claim in claims:
            if claim.sector_id in sectors:
                by_request[claim.request_id.id][claim.sector_id] += (
                    claim.quantity_billed)
        result = {}
        for request in self:
            lines = []
            for sector, quantity in by_request.get(request.id, {}).items():
                before = done[sector]
                done[sector] += quantity
                if done[sector] > sector.quantity + 0.001:
                    lines.append(self.env._(
                        "%(sector)s: %(claimed)s claimed, %(before)s approved "
                        "before, %(agreed)s agreed",
                        sector=sector.display_name,
                        claimed=formatLang(self.env, quantity, digits=3),
                        before=formatLang(self.env, before, digits=3),
                        agreed=formatLang(self.env, sector.quantity, digits=3)))
            if lines:
                result[request] = lines
        return result

    def _construction_may_approve_over_claimed(self):
        """Who may approve a certificate past its sectors' quantities.

        The one place this is decided, as on a measurement: work beyond what
        was agreed can be genuine, and somebody answerable for the job or for
        the subcontracts says so - the project's own manager, or a
        subcontracts administrator. An approver alone cannot.
        """
        self.ensure_one()
        user = self.env.user
        project = (self.project_id or self.contract_id.project_id).sudo()
        return (user == project.user_id
                or user.has_group('construction_subcontract.group_subcontract_manager'))

    def _construction_check_retention_release(self):
        """No certificate releases more retention than is held.

        Held is what the contract's approved certificates kept back, less
        what they released already: the release line is typed, and a figure
        past it would debit the subcontractor's retention account beyond
        nothing. Certificates approved together count against one another.
        """
        releasing = self.filtered(
            lambda r: r.certificate_line_ids.filtered('is_retention_release'))
        if not releasing:
            return
        balances = releasing.contract_id._construction_certificate_balances()
        for request in releasing:
            balance = balances.get(request.contract_id.id) or dict.fromkeys(
                ('held', 'released'), 0.0)
            left = balance['held'] - balance['released']
            release = request.certificate_retention_release
            if request.currency_id.compare_amounts(release, left) > 0:
                raise UserError(self.env._(
                    "%(certificate)s releases %(release)s of retention, and "
                    "%(contract)s has %(left)s left to release: %(held)s held "
                    "on its approved certificates, %(released)s of it "
                    "released already. Correct the release line.",
                    certificate=request.display_name,
                    release=request._construction_format_money(release),
                    contract=request.contract_id.display_name,
                    left=request._construction_format_money(left),
                    held=request._construction_format_money(balance['held']),
                    released=request._construction_format_money(balance['released'])))
            balance['released'] += release

    def _construction_format_money(self, amount):
        return format_amount(self.env, amount, self.currency_id)

    def _on_approved(self):
        super()._on_approved()
        # A locked certificate was certified before materials existed.
        requests = self.filtered(
            lambda r: r.type_code == 'SPC' and not r.certificate_locked)
        for key, moves in requests._construction_materials_moves().items():
            if moves:
                moves.sudo().write({'construction_certificate_id': key})

    def _construction_release_materials(self):
        """The issues a certificate counted are free again."""
        moves = self.env['stock.move'].sudo().search(
            [('construction_certificate_id', 'in', self.ids)])
        if moves:
            moves.write({'construction_certificate_id': False})

    def _construction_unlock_reopened(self):
        """A certificate back in draft is worked out again from its lines.

        Approval locked its figures; one taken back to be corrected is being
        certified afresh, so the lock goes and the money follows what is
        typed. (An approved certificate does not come back: reset, revise
        and reject all refuse it.)
        """
        reopened = self.filtered(
            lambda r: r.type_code == 'SPC' and r.state == 'draft'
            and r.certificate_locked)
        if reopened:
            reopened.write({'certificate_locked': False})

    def action_reset_to_draft(self):
        res = super().action_reset_to_draft()
        self._construction_release_materials()
        self._construction_unlock_reopened()
        return res

    def action_reject(self):
        res = super().action_reject()
        self._construction_release_materials()
        return res

    def action_revise(self):
        res = super().action_revise()
        self._construction_release_materials()
        self._construction_unlock_reopened()
        return res

    def action_cancel(self):
        res = super().action_cancel()
        self._construction_release_materials()
        return res

    def _keep_certified_figures(self):
        """Hand a locked certificate the figures it already holds.

        The ORM wants every stored field it asked us to compute assigned, and
        reading one of them here would ask it to compute again. So the stored
        value is read straight from the table, one query for the record, and
        put back as it is.
        """
        names = FIGURES
        if not self.id:
            for name in names:
                self[name] = 0.0
            return
        self.flush_recordset(names)
        self.env.cr.execute(
            "SELECT %s FROM construction_request WHERE id = %%s" % ', '.join(names),
            [self.id])
        row = self.env.cr.fetchone() or (0.0,) * len(names)
        for name, value in zip(names, row):
            self[name] = value or 0.0

    def _amount_to_spell(self):
        """A certificate spells the net payable, not the amount asked for.

        The field itself is declared once, in construction_requests. This says which
        number this kind of request puts in words - and nothing else on the
        request has to know that certificates are different.
        """
        if self.type_code == 'SPC':
            return self.certificate_net
        return super()._amount_to_spell()

    # An override replaces the dependencies rather than adding to them, so the
    # base ones are repeated here. Leaving them out would mean the spelling
    # went stale the moment somebody changed the amount on a request that is
    # not a certificate.
    @api.depends('amount', 'currency_id', 'certificate_net')
    def _compute_amount_in_words(self):
        return super()._compute_amount_in_words()

    @api.onchange('contract_id')
    def _onchange_contract_id(self):
        for request in self:
            if request.contract_id and not request.project_id:
                request.project_id = request.contract_id.project_id

    def action_submit(self):
        """A certificate has to say what it is claimed against."""
        for request in self:
            if request.type_code == 'SPC' and not request.contract_id:
                raise UserError(self.env._(
                    "A payment certificate has to name the contract it is "
                    "claimed against."))
            request._construction_check_contract_running()
            if request.type_code == 'SPC' and not request.certificate_date:
                request.certificate_date = fields.Date.context_today(request)
        result = super().action_submit()
        # Not a block: the approvers are told, and the one who approves past
        # the ceiling is recorded on approval.
        for request, text in self._construction_over_ceiling().items():
            request.message_post(body=Markup("<p>%s</p><p>%s</p>") % (
                self.env._("This certificate takes the contract past its "
                           "agreed ceiling:"), text))
        return result


class ConstructionRequestCertificateLine(models.Model):
    _name = 'construction.request.certificate.line'
    _inherit = ['construction.certificate.lock.mixin']
    _description = "Payment Certificate Line"
    _order = 'request_id, sequence, id'

    request_id = fields.Many2one(
        'construction.request', string="Certificate", required=True,
        ondelete='cascade', index=True,
    )

    def _construction_lock_requests(self):
        return self.request_id

    @api.model
    def _construction_create_requests(self, vals_list):
        return self.env['construction.request'].browse(
            [v['request_id'] for v in vals_list if v.get('request_id')])
    contract_id = fields.Many2one(related='request_id.contract_id', store=True, index=True)
    company_id = fields.Many2one(related='request_id.company_id', store=True)
    currency_id = fields.Many2one(related='request_id.currency_id')
    state = fields.Selection(related='request_id.state', store=True, index=True)

    sequence = fields.Integer(string="Sequence", default=10)
    line_no = fields.Integer(string="SL. No.")
    item_id = fields.Many2one(
        'construction.subcontract.item', string="Item", required=True, index=True,
        domain="[('contract_id', '=', contract_id)]",
    )
    name = fields.Char(string="Description")
    unit = fields.Selection(related='item_id.unit')
    unit_price = fields.Monetary(
        string="Unit Price",
        help="The contract rate, unless this certificate agreed another.",
    )

    claim_ids = fields.One2many(
        'construction.request.certificate.claim', 'line_id', string="Sectors")
    # How many of the things counted in the sectors make one priced unit.
    #
    # An item may be quoted per set and installed a piece at a time: the sector
    # rows add up to 188 pieces, while the item is priced for a set of four.
    # The line is 47 units, not 188. The factor is the same on every sector of
    # a line, so it is held on the line.
    pieces_per_unit = fields.Float(
        string="Pieces per Unit", default=1.0,
        digits='Product Unit of Measure',
        help="One when the sectors are counted in the unit the item is priced "
             "in, which is usually. Four when four of them make one.",
    )
    # Six decimals, not the two of "Product Unit of Measure". A crane hired
    # for 1.196 months, a set of four claimed 19 pieces at a time: the line
    # quantity is a fraction, and rounding it to the hundredth before the
    # multiplication would put the certificate off what was signed. The views
    # show three.
    quantity = fields.Float(
        string="Quantity", compute='_compute_quantity', store=True,
        digits=(16, 6),
        help="What the sectors below add up to, in the unit the item is priced "
             "in. A certificate claims against sectors, never against an item "
             "as a whole.",
    )
    # Progressive payment. A subcontractor is paid for a line in instalments:
    # it may be billed 11% in this certificate and 16.5% in the next. Its
    # amount is quantity x price x % / 100, so a certificate reads the share
    # billed now and not the whole line at once.
    billed_percent = fields.Float(
        string="Billed %", default=100.0, digits=(12, 4),
        help="The share of quantity x unit price that is billed in this "
             "certificate, for progressive payments. 100 bills the whole "
             "line; 11 bills eleven per cent of it now and leaves the rest "
             "for later certificates.",
    )
    amount = fields.Monetary(
        string="Amount", compute='_compute_amount', store=True)
    # Whether this line is the advance being drawn down: the single fact the
    # arithmetic turns on.
    is_advance_payment = fields.Boolean(
        string="Advance Payment",
        help="This line is the advance being drawn, not work done. A "
             "certificate carrying one has nothing retained and nothing "
             "recovered against it.",
    )
    # The retention held on earlier certificates, handed over - usually half
    # at completion and half at the end of the maintenance period. Like the
    # advance, it is money and not work: the line is entered as one unit of
    # an item at the amount released, it counts for nothing against the
    # sector it is entered on, and it is billed back on the subcontractor's
    # retention account.
    is_retention_release = fields.Boolean(
        string="Retention Release",
        help="This line releases retention held on earlier certificates, not "
             "work done. It is left out of the work done, nothing is retained "
             "or recovered on it, and it is added to the sub total.",
    )

    @api.constrains('is_advance_payment', 'is_retention_release')
    def _check_advance_or_release(self):
        for line in self:
            if line.is_advance_payment and line.is_retention_release:
                raise ValidationError(self.env._(
                    "A certificate line draws the advance or releases "
                    "retention, not both."))

    @api.depends('claim_ids.quantity', 'pieces_per_unit')
    def _compute_quantity(self):
        for line in self:
            pieces = sum(line.claim_ids.mapped('quantity'))
            # A factor of zero is somebody clearing the field rather than
            # meaning anything by it; dividing by it would lose the line.
            line.quantity = (pieces / line.pieces_per_unit
                             if line.pieces_per_unit else pieces)

    @api.constrains('billed_percent')
    def _check_billed_percent(self):
        for line in self:
            if not 0.0 <= line.billed_percent <= 100.0:
                raise ValidationError(self.env._(
                    "The billed percentage of a certificate line has to be "
                    "between 0 and 100."))

    @api.depends('quantity', 'unit_price', 'billed_percent')
    def _compute_amount(self):
        for line in self:
            line.amount = (line.quantity * line.unit_price
                           * line.billed_percent / 100.0)

    @api.onchange('item_id')
    def _onchange_item_id(self):
        for line in self:
            if not line.item_id:
                continue
            if not line.name:
                line.name = line.item_id.name
            if not line.unit_price:
                line.unit_price = line.item_id.unit_price


class ConstructionRequestCertificateClaim(models.Model):
    _name = 'construction.request.certificate.claim'
    _inherit = ['construction.certificate.lock.mixin']
    _description = "Payment Certificate Sector Claim"
    _order = 'line_id, sequence, id'

    line_id = fields.Many2one(
        'construction.request.certificate.line', string="Line", required=True,
        ondelete='cascade', index=True,
    )

    def _construction_lock_requests(self):
        return self.line_id.request_id

    @api.model
    def _construction_create_requests(self, vals_list):
        return self.env['construction.request.certificate.line'].browse(
            [v['line_id'] for v in vals_list if v.get('line_id')]
        ).request_id
    request_id = fields.Many2one(related='line_id.request_id', store=True, index=True)
    state = fields.Selection(related='line_id.state', store=True, index=True)
    currency_id = fields.Many2one(related='line_id.currency_id')
    sequence = fields.Integer(string="Sequence", default=10)

    sector_id = fields.Many2one(
        'construction.subcontract.sector', string="Sector", required=True, index=True,
        domain="[('item_id', '=', parent.item_id)]",
    )
    name = fields.Char(string="Description")
    quantity = fields.Float(
        string="Quantity", required=True, digits=(16, 6))
    # What this claim counts for against the sector. A claim of 46 doors billed
    # at 11% has done 5.06 doors of work as far as the certificate goes; the
    # next one at 16.5% adds 7.59. Counting the raw 46 each time would put the
    # sector at 92 doors after two instalments. Stored so the sector can add it
    # up in one grouped read.
    quantity_billed = fields.Float(
        string="Billed Quantity", compute='_compute_quantity_billed',
        store=True, digits=(16, 6),
        help="The claimed quantity times the billed percentage of its line: "
             "the part of the sector this claim actually certifies.",
    )
    quantity_agreed = fields.Float(
        related='sector_id.quantity', string="Sector Quantity")
    quantity_certified_before = fields.Float(
        string="Certified Before", compute='_compute_before',
        digits='Product Unit of Measure',
        help="What earlier certificates have already claimed on this sector.",
    )
    over_claimed = fields.Boolean(
        string="Over Claimed", compute='_compute_before',
        help="This claim and the ones before it come to more than the sector "
             "was agreed at. Such a certificate is approved by the project's "
             "manager or a subcontracts administrator only.",
    )

    contract_type = fields.Selection(related='sector_id.contract_type')

    @api.depends('quantity', 'line_id.billed_percent',
                 'line_id.is_retention_release')
    def _compute_quantity_billed(self):
        for claim in self:
            # Retention released certifies no work on the sector it is
            # entered on: it is money held earlier, handed over.
            claim.quantity_billed = (
                0.0 if claim.line_id.is_retention_release
                else claim.quantity * claim.line_id.billed_percent / 100.0)

    @api.depends('sector_id', 'quantity', 'line_id.billed_percent',
                 'sector_id.contract_id.contract_type')
    def _compute_before(self):
        for claim in self:
            if not claim.sector_id:
                claim.quantity_certified_before = 0.0
                claim.over_claimed = False
                continue
            others = self.sudo().search([
                ('sector_id', '=', claim.sector_id.id),
                ('state', 'not in', ('draft', 'rejected', 'cancelled')),
                ('id', '!=', claim._origin.id or 0),
            ])
            before = sum(others.mapped('quantity_billed'))
            claim.quantity_certified_before = before
            # A rate only contract has no quantity to run past: the sector's
            # quantity is "as much as is needed", never a limit.
            claim.over_claimed = (
                claim.sector_id.contract_id.contract_type != 'rate_only'
                and before + claim.quantity_billed
                > claim.sector_id.quantity + 0.001)

    @api.onchange('sector_id')
    def _onchange_sector_id(self):
        for claim in self:
            if claim.sector_id and not claim.name:
                claim.name = claim.sector_id.name
