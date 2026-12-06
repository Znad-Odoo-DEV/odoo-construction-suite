# -*- coding: utf-8 -*-
"""The vendor bill of a site payment certificate, made from the certificate.

The accountant typed every one of these from the paper certificate: an expense
line per item on the project, the retention held as a credit on the
subcontractor's retention account, the advance recovered as a credit on his
advance account, the penalty, and the VAT on what is left. The certificate has
every one of those figures already, and the contract's purchase order has the
lines: so the bill is made from them.

What the certificate certifies is received on the purchase order, line by
line, and the bill bills what was just received - the way Odoo bills a
service ordered on a purchase order. Received is the work-done equivalent:

    certificate line quantity x billed % / 100 / P

where P is the contract's progress share when the certificate is grossed up
(paid on progress), and 1 otherwise. Received quantity x rate is then the
line's share of the payable before deductions, which is what the
subcontractor's tax invoice bills.

A received quantity is rounded to the unit's precision, and the certified
figures to the cent, so the work lines rarely come to the certified amount to
the cent. The difference goes on one adjustment line on the first work line's
account and project, rather than into the quantities: what was received stays
what the site measured. A certificate locked at its certified figures is
billed the same way, at those figures, and its adjustment line carries
whatever the old rule made of them.

The materials the company issued to the subcontractor come off as one credit
line on the company's subcontract materials account, with VAT, which is where
the issues were debited when they left the store. Like the issues it carries
no analytic: only the lines on cost and income accounts are on the project.

Retention released on a certificate is billed back where it was held: a
debit on the subcontractor's retention account, one line per release line, at
its amount and with its VAT. It is not work, so nothing is received for it.

The bill is left in draft for the accountant, and it is checked before it is
handed over: before VAT it comes to the certificate's sub total and with VAT
to its net payable, or nothing is made at all. It is dated with the
subcontractor's tax invoice when the certificate has its date, and otherwise
left undated for the accountant.
"""
import copy
from collections import defaultdict

from odoo import Command, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_is_zero, float_round, format_amount

from .purchase_order import SILENT_CONTEXT

# Bills settled, or settled as far as the vendor is concerned: "in payment" is
# paid and waiting for the bank statement to say so.
_PAID = ('paid', 'in_payment')
# How far the bill may be from the certificate and still be the certificate:
# the cent of each of the few figures rounded on both sides.
_TOLERANCE = 0.05


class ConstructionRequestCertificateLine(models.Model):
    _inherit = 'construction.request.certificate.line'

    construction_qty_received = fields.Float(
        string="Received on Order", copy=False, readonly=True,
        digits='Product Unit',
        help="What this line has received on the contract's purchase order "
             "when its certificate was billed: the work-done equivalent of "
             "its quantity, grossed up when the contract is paid on "
             "progress.")


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    construction_has_bill = fields.Boolean(
        string="Billed", compute='_compute_construction_bill_state',
        help="The certificate has a vendor bill that is not cancelled.")
    construction_bill_payment_state = fields.Selection(
        [('not_paid', "Not Paid"), ('partial', "Partially Paid"),
         ('paid', "Paid")],
        string="Bill Payment", compute='_compute_construction_bill_state',
        help="Whether the vendor bill of this certificate has been paid. A "
             "bill still in draft is not paid.")

    def _compute_construction_bill_state(self):
        # Read as the system, like the counts: whoever reads a certificate is
        # told whether it is billed and paid, whether or not they may open
        # the bill itself.
        bills = self.env['account.move'].sudo().search_fetch(
            [('construction_request_id', 'in', self._origin.ids),
             ('move_type', '=', 'in_invoice'), ('state', '!=', 'cancel')],
            ['construction_request_id', 'state', 'payment_state'])
        states = defaultdict(list)
        for bill in bills:
            if bill.state == 'posted' and bill.payment_state == 'reversed':
                # Fully credited: as good as cancelled, the work can be billed
                # again or the certificate cancelled.
                continue
            states[bill.construction_request_id.id].append(
                bill.payment_state if bill.state == 'posted' else 'not_paid')
        for request in self:
            found = states.get(request._origin.id or request.id, [])
            request.construction_has_bill = bool(found)
            if not found:
                request.construction_bill_payment_state = False
            elif all(state in _PAID for state in found):
                request.construction_bill_payment_state = 'paid'
            elif any(state in _PAID + ('partial',) for state in found):
                request.construction_bill_payment_state = 'partial'
            else:
                request.construction_bill_payment_state = 'not_paid'

    # ------------------------------------------------------------------
    # the button
    # ------------------------------------------------------------------
    def action_create_bill(self):
        """Make the draft vendor bill of approved payment certificates."""
        if not self.env.user.has_group('account.group_account_invoice'):
            raise AccessError(self.env._(
                "Only somebody who bills vendors can bill a payment "
                "certificate."))
        bills = self.env['account.move']
        for request in self.with_context(**SILENT_CONTEXT):
            bills |= request._construction_create_bill()
        if len(bills) == 1:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'account.move',
                'res_id': bills.id,
                'view_mode': 'form',
                'views': [(False, 'form')],
            }
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Bills"),
            'res_model': 'account.move',
            'domain': [('id', 'in', bills.ids)],
            'view_mode': 'list,form',
        }

    # ------------------------------------------------------------------
    # the bill
    # ------------------------------------------------------------------
    def _construction_create_bill(self):
        self.ensure_one()
        if self.type_code != 'SPC':
            raise UserError(self.env._(
                "%s is not a payment certificate.", self.display_name))
        if self.state != 'approved':
            raise UserError(self.env._(
                "%s is not approved. A payment certificate is billed once it "
                "is approved.", self.display_name))
        if self.construction_has_bill:
            raise UserError(self.env._(
                "%s is billed already. Cancel its bill first to bill it "
                "again.", self.display_name))
        if not self.contract_id:
            raise UserError(self.env._(
                "%s names no contract, so there is nothing to bill it "
                "against.", self.display_name))
        # The contract's accounts, rates and items are its set-up, which the
        # accountant billing a certificate he can see needs to read and is
        # not always given the subcontract rights to. Read only.
        contract = self.contract_id.sudo()
        if contract.company_id != self.company_id:
            raise UserError(self.env._(
                "%(certificate)s and its contract %(contract)s belong to "
                "different companies.",
                certificate=self.display_name,
                contract=contract.display_name))
        currency = self.currency_id
        taxes = contract._construction_vat_taxes()
        analytic = contract._construction_analytic_distribution()

        retention = self.certificate_retention
        recovery = self.certificate_advance_recovery
        penalty = self.certificate_penalty if self.has_penalty else 0.0
        materials = self.certificate_materials
        releases = self.certificate_line_ids.filtered('is_retention_release')
        release = currency.round(sum(releases.mapped('amount')))
        # What the lines before deductions come to: the certificate's own sub
        # total with what came off it put back, and the retention it releases
        # taken out. That is its payable before deductions - the figures as
        # certified, when it is locked.
        before_deductions = currency.round(
            self.certificate_subtotal + retention + recovery + penalty
            + materials - release)
        if abs(before_deductions - self.certificate_payable) > _TOLERANCE:
            raise UserError(self.env._(
                "The figures of %(certificate)s do not add up: %(payable)s "
                "payable before deductions, less %(retention)s retention, "
                "%(recovery)s advance recovered, %(penalty)s penalty and "
                "%(materials)s materials is not its sub total of "
                "%(subtotal)s. Correct the certificate "
                "before billing it.",
                certificate=self.display_name,
                payable=self._construction_money(self.certificate_payable),
                retention=self._construction_money(retention),
                recovery=self._construction_money(recovery),
                penalty=self._construction_money(penalty),
                materials=self._construction_money(materials),
                subtotal=self._construction_money(self.certificate_subtotal)))

        advance_lines = self.certificate_line_ids.filtered('is_advance_payment')
        if not (self.certificate_line_ids - releases):
            # Only retention released: nothing is done or handed over.
            line_values = []
        elif advance_lines:
            # The advance is money handed over, not work received: one line
            # on the subcontractor's advance account, which the later
            # certificates credit back as they recover it.
            line_values = [self._construction_advance_payment_line(
                contract, before_deductions, taxes)]
        else:
            line_values = self._construction_receive_work(contract, taxes, analytic)
        line_values += self._construction_deduction_lines(
            contract, retention, recovery, penalty, materials, taxes,
            analytic)
        line_values += self._construction_release_lines(contract, releases, taxes)

        bill = self.env['account.move'].with_company(self.company_id).create({
            'move_type': 'in_invoice',
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'currency_id': currency.id,
            # The bill date is the date of the subcontractor's tax invoice:
            # input VAT is recovered on a tax invoice held, in the period it
            # is dated, and the certificate date is only when the work was
            # measured. A certificate without one leaves the date for the
            # accountant to take off the invoice when it arrives - Odoo will
            # not post a bill without it - and the accounting date is Odoo's,
            # which moves it past a tax lock date where there is one.
            'invoice_date': self.tax_invoice_date or False,
            'ref': self.invoice_ref or False,
            'invoice_origin': self.name,
            'construction_request_id': self.id,
            'invoice_line_ids': [Command.create(vals) for vals in line_values],
        })
        if not advance_lines and self.certificate_line_ids - releases:
            self._construction_adjust_work(bill, before_deductions, taxes, analytic)
        if taxes:
            self._construction_align_vat(bill)
        self._construction_check_bill(bill)
        return bill

    def _construction_money(self, amount):
        return format_amount(self.env, amount, self.currency_id)

    def _construction_work_share(self, contract):
        """P: the share of the whole the certificate's work is, 1 when none.

        Grossed up means paid on progress: the work done is the share P of
        the whole, and the order is received the whole.
        """
        self.ensure_one()
        if (self.currency_id.compare_amounts(
                self.certificate_payable, self.certificate_gross) != 0
                and 0.0 < contract.progressive_percent < 1.0):
            return contract.progressive_percent
        return 1.0

    def _construction_equivalent_quantity(self, line, share):
        """What a certificate line counts for on the order, in the item's unit.

        The one figure both the bill (what it receives) and the order (what is
        already done, so no longer to come) are worked out from:
        quantity x billed % / 100 / P.
        """
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        return float_round(
            line.quantity * line.billed_percent / 100.0 / share,
            precision_digits=precision)

    def _construction_receive_work(self, contract, taxes, analytic):
        """Receive the certified work on the order; one bill line per line."""
        # The order is made as the system if the contract has none yet (see
        # _construction_ensure_purchase_order); what is received on it is written as
        # the accountant, whose role lets him record it.
        order = contract._construction_ensure_purchase_order().with_env(self.env)
        order_lines = {}
        for order_line in order.order_line:
            order_lines.setdefault(order_line.construction_item_id.id, order_line)
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        share = self._construction_work_share(contract)
        received = defaultdict(float)
        received_by_line = {}
        values = []
        for line in self.certificate_line_ids.filtered(
                lambda line: not line.is_retention_release):
            item = line.item_id.sudo()
            order_line = order_lines.get(item.id)
            if not order_line:
                raise UserError(self.env._(
                    "%(item)s is not on the purchase order of %(contract)s.",
                    item=item.display_name, contract=contract.display_name))
            quantity = self._construction_equivalent_quantity(line, share)
            # Only what this line has not received already: a certificate
            # billed again after its bill was cancelled is the same work, not
            # more of it.
            received[order_line] += quantity - line.construction_qty_received
            received_by_line[line] = quantity
            if float_is_zero(quantity, precision_digits=precision):
                continue
            vals = {
                'display_type': 'product',
                'purchase_line_id': order_line.id,
                'product_id': order_line.product_id.id,
                'product_uom_id': order_line.product_uom_id.id,
                'name': line.name or item.name,
                'quantity': quantity,
                # The rate certified, which is the order's unless the
                # certificate agreed another for this line.
                'price_unit': line.unit_price,
                'tax_ids': [Command.set(taxes.ids)],
                'analytic_distribution': analytic,
            }
            if item.account_id:
                vals['account_id'] = item.account_id.id
            values.append(vals)
        # One write per order line: each has its own received quantity.
        for order_line, quantity in received.items():
            if not float_is_zero(quantity, precision_digits=precision):
                order_line.qty_received = order_line.qty_received + quantity
        # What each line has received, kept by the system on the line: it is
        # a record of what this button did, not something anybody enters.
        for line, quantity in received_by_line.items():
            line.sudo().construction_qty_received = quantity
        return values

    def _construction_advance_payment_line(self, contract, amount, taxes):
        account = contract.advance_account_id
        if not account:
            raise UserError(self.env._(
                "%(certificate)s draws the advance of %(contract)s, which has "
                "no advance account. Set the subcontractor's advance account "
                "on the contract before billing it.",
                certificate=self.display_name,
                contract=contract.display_name))
        return {
            'name': self.env._("Advance payment - %s", self.name),
            'quantity': 1.0,
            'price_unit': amount,
            'account_id': account.id,
            'tax_ids': [Command.set(taxes.ids)],
        }

    def _construction_deduction_lines(self, contract, retention, recovery, penalty,
                             materials, taxes, analytic):
        """What comes off the certificate, each on the account it goes to.

        VAT is on every one of them, because the certificate charges VAT on
        its sub total - the work less what came off it.
        """
        values = []
        if retention:
            if not contract.retention_account_id:
                raise UserError(self.env._(
                    "%(certificate)s holds %(amount)s retention, and "
                    "%(contract)s has no retention account. Set the "
                    "subcontractor's retention account on the contract "
                    "before billing it.",
                    certificate=self.display_name,
                    amount=self._construction_money(retention),
                    contract=contract.display_name))
            values.append({
                'name': self.env._("Retention held - %s", self.name),
                'quantity': 1.0,
                'price_unit': -retention,
                'account_id': contract.retention_account_id.id,
                'tax_ids': [Command.set(taxes.ids)],
            })
        if recovery:
            if not contract.advance_account_id:
                raise UserError(self.env._(
                    "%(certificate)s recovers %(amount)s of the advance, and "
                    "%(contract)s has no advance account. Set the "
                    "subcontractor's advance account on the contract before "
                    "billing it.",
                    certificate=self.display_name,
                    amount=self._construction_money(recovery),
                    contract=contract.display_name))
            values.append({
                'name': self.env._("Advance recovered - %s", self.name),
                'quantity': 1.0,
                'price_unit': -recovery,
                'account_id': contract.advance_account_id.id,
                'tax_ids': [Command.set(taxes.ids)],
            })
        if penalty:
            account = self.company_id.construction_penalty_account_id
            if not account:
                raise UserError(self.env._(
                    "%(certificate)s deducts a penalty of %(amount)s, and "
                    "%(company)s has no account for subcontract penalties. "
                    "Set it in the Accounting settings before billing it.",
                    certificate=self.display_name,
                    amount=self._construction_money(penalty),
                    company=self.company_id.name))
            values.append({
                'name': self.env._("Penalty - %s", self.penalty_reason or self.name),
                'quantity': 1.0,
                'price_unit': -penalty,
                'account_id': account.id,
                'tax_ids': [Command.set(taxes.ids)],
                # the penalty takes cost off the job it was incurred on, as
                # long as its account is one of cost or income
                'analytic_distribution': self._construction_profit_and_loss_analytic(
                    account, analytic),
            })
        if materials:
            account = self.company_id.construction_subcontract_material_account_id
            if not account:
                raise UserError(self.env._(
                    "%(certificate)s deducts %(amount)s of materials issued "
                    "to the subcontractor, and %(company)s has no account "
                    "for them. Set the subcontract materials account in the "
                    "Accounting settings before billing it.",
                    certificate=self.display_name,
                    amount=self._construction_money(materials),
                    company=self.company_id.name))
            values.append({
                'name': self.env._("Materials issued - %s", self.name),
                'quantity': 1.0,
                'price_unit': -materials,
                'account_id': account.id,
                'tax_ids': [Command.set(taxes.ids)],
                # No analytic on a balance sheet account. The issue to the
                # subcontractor charged nothing to the job (Dr materials
                # recoverable, Cr the store), so the credit that clears it
                # takes nothing off the job either: with the project on it,
                # the job's analytic cost fell by materials it never carried.
                'analytic_distribution': self._construction_profit_and_loss_analytic(
                    account, analytic),
            })
        return values

    @staticmethod
    def _construction_profit_and_loss_analytic(account, analytic):
        """The project's analytic on a cost or income account, none elsewhere.

        Analytic accounting slices the profit and loss by job. A line on a
        balance sheet account (an asset recoverable from the subcontractor,
        his retention or advance) is no cost and no income of the job, so it
        carries no analytic.
        """
        if account.internal_group in ('expense', 'income'):
            return analytic
        return False

    def _construction_release_lines(self, contract, releases, taxes):
        """Retention released: a debit on the account it was held on."""
        if not releases:
            return []
        if not contract.retention_account_id:
            raise UserError(self.env._(
                "%(certificate)s releases retention, and %(contract)s has no "
                "retention account. Set the subcontractor's retention account "
                "on the contract before billing it.",
                certificate=self.display_name,
                contract=contract.display_name))
        return [{
            'name': line.name or self.env._("Retention released - %s", self.name),
            'quantity': 1.0,
            'price_unit': line.amount,
            'account_id': contract.retention_account_id.id,
            'tax_ids': [Command.set(taxes.ids)],
        } for line in releases]

    def _construction_adjust_work(self, bill, before_deductions, taxes, analytic):
        """Bring the work lines to the amount certified, on one line."""
        work = bill.invoice_line_ids.filtered('purchase_line_id')
        difference = self.currency_id.round(
            before_deductions - sum(work.mapped('price_subtotal')))
        if self.currency_id.is_zero(difference):
            return
        if not work:
            raise UserError(self.env._(
                "%(certificate)s certifies %(amount)s of work and none of its "
                "lines receives anything on the purchase order. Check its "
                "quantities.",
                certificate=self.display_name,
                amount=self._construction_money(before_deductions)))
        bill.write({'invoice_line_ids': [Command.create({
            'name': self.env._("Adjustment to the amount certified on %s",
                               self.name),
            'quantity': 1.0,
            'price_unit': difference,
            'account_id': work[:1].account_id.id,
            'tax_ids': [Command.set(taxes.ids)],
            'analytic_distribution': self._construction_profit_and_loss_analytic(
                work[:1].account_id, analytic),
        })]})

    def _construction_align_vat(self, bill):
        """Give the bill the certificate's VAT when only rounding parts them.

        The certificate charges VAT once, on its sub total, and so does the
        subcontractor's tax invoice. A company rounding VAT per line - the
        UAE chart does - rounds it on every line of the bill, and on a long
        certificate the half cents add up. The accountant corrects that in
        the bill's tax total, which Odoo lets him do on a vendor bill; this
        does the same, and only within what rounding can explain: half a
        cent a line.
        """
        currency = bill.currency_id
        difference = currency.round(self.certificate_vat - bill.amount_tax)
        if currency.is_zero(difference):
            return
        taxed = bill.invoice_line_ids.filtered('tax_ids')
        if abs(difference) > 0.005 * len(taxed) + currency.rounding / 2:
            return
        totals = copy.deepcopy(bill.tax_totals)
        groups = [group for subtotal in totals.get('subtotals', [])
                  for group in subtotal.get('tax_groups', [])]
        if len(groups) != 1:
            return
        groups[0]['tax_amount_currency'] += difference
        bill.tax_totals = totals

    def _construction_check_bill(self, bill):
        if (abs(bill.amount_untaxed - self.certificate_subtotal) > _TOLERANCE
                or abs(bill.amount_total - self.certificate_net) > _TOLERANCE):
            raise UserError(self.env._(
                "The bill made from %(certificate)s comes to %(untaxed)s "
                "before VAT and %(total)s with it, while the certificate's "
                "sub total is %(subtotal)s and its net payable %(net)s. "
                "Nothing was billed: check the certificate's lines and the "
                "contract's VAT.",
                certificate=self.display_name,
                untaxed=self._construction_money(bill.amount_untaxed),
                total=self._construction_money(bill.amount_total),
                subtotal=self._construction_money(self.certificate_subtotal),
                net=self._construction_money(self.certificate_net)))

    # ------------------------------------------------------------------
    # cancelling an approved certificate
    # ------------------------------------------------------------------
    def action_cancel_certificate(self):
        """The Cancel button of an approved certificate: asks for the reason."""
        self.ensure_one()
        if not self._construction_may_approve_over_claimed():
            raise UserError(self.env._(
                "Only the project's manager or a subcontracts administrator "
                "can cancel the approved certificate %s.", self.display_name))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Cancel Payment Certificate"),
            'res_model': 'construction.request.cancel.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_id': self.id},
        }

    def _reverse_what_it_produced(self):
        """An approved payment certificate is cancelled by undoing its bills
        and what it received on the order; the materials it deducted are
        released by the cancel itself."""
        if self.type_code != 'SPC':
            return super()._reverse_what_it_produced()
        self.ensure_one()
        if not self._construction_may_approve_over_claimed():
            raise UserError(self.env._(
                "Only the project's manager or a subcontracts administrator "
                "can cancel the approved certificate %s.", self.display_name))
        # Read and cancelled as the system: the project's manager has no
        # rights on bills, and what is refused is decided here.
        bills = self.env['account.move'].sudo().search([
            ('construction_request_id', '=', self.id), ('move_type', '=', 'in_invoice'),
            ('state', '!=', 'cancel')])
        standing = bills.filtered(
            lambda bill: bill.state == 'posted'
            and bill.payment_state != 'reversed')
        if standing:
            raise UserError(self.env._(
                "%(certificate)s has a posted bill: %(bills)s. Make a credit "
                "note of it first (Reverse on the bill), then cancel the "
                "certificate.",
                certificate=self.display_name,
                bills=", ".join(standing.mapped('display_name'))))
        drafts = bills.filtered(lambda bill: bill.state == 'draft')
        if drafts:
            drafts.button_cancel()
        self._construction_take_back_received_work()
        return True

    def _construction_take_back_received_work(self):
        """What the certificate received on the contract's order is not
        received any more."""
        self.ensure_one()
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        lines = self.certificate_line_ids.sudo().filtered(
            lambda line: not float_is_zero(
                line.construction_qty_received, precision_digits=precision))
        order = self.contract_id.sudo().purchase_order_id
        order_lines = {}
        for order_line in order.order_line:
            order_lines.setdefault(order_line.construction_item_id.id, order_line)
        taken = defaultdict(float)
        for line in lines:
            order_line = order_lines.get(line.item_id.id)
            if order_line:
                taken[order_line] += line.construction_qty_received
        for order_line, quantity in taken.items():
            order_line.qty_received = order_line.qty_received - quantity
        lines.write({'construction_qty_received': 0.0})
