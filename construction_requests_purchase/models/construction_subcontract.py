# -*- coding: utf-8 -*-
"""A subcontract's commitment, as the purchase order Odoo bills against.

The contract has always been the commitment on paper, and the accountant typed
every bill from the certificate by hand: the expense lines, the retention held,
the advance recovered, the VAT. Odoo has the document for a commitment that is
billed as it is delivered - a purchase order billed on received quantities -
and a contract maps onto it line for line: one item, one order line, at the
item's rate. The certificates then say what has been received, and the bill is
made from that.

One order per contract, made once and completed when items are added later.
The two accounts the deductions go to are held on the contract, because each
subcontractor has his own: "Retention from Contractors - <vendor>" and
"Advance - <vendor>" in the chart of accounts.
"""
from collections import defaultdict

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError

from .purchase_order import SILENT_CONTEXT

# The account types a bill line may not be posted to: the vendor's own payable
# is the bill's balance, not a line of it, and cash or off balance accounts are
# not what a deduction is.
_NOT_A_BILL_LINE = ('asset_receivable', 'liability_payable', 'asset_cash',
                    'liability_credit_card', 'off_balance')


class ConstructionSubcontract(models.Model):
    _inherit = 'construction.subcontract'
    # Every account and order named on a contract belongs to its company.
    _check_company_auto = True

    retention_account_id = fields.Many2one(
        'account.account', string="Retention Account", check_company=True,
        domain=[('account_type', 'not in', _NOT_A_BILL_LINE)],
        help="Where the retention held on this subcontractor's certificates "
             "is credited, and debited again when it is released: his own "
             "\"Retention from Contractors\" account (230xxx).")
    advance_account_id = fields.Many2one(
        'account.account', string="Advance Account", check_company=True,
        domain=[('account_type', 'not in', _NOT_A_BILL_LINE)],
        help="Where the advance paid to this subcontractor is debited, and "
             "credited as the certificates recover it: his own \"Advance\" "
             "account (122xxx).")
    purchase_order_id = fields.Many2one(
        'purchase.order', string="Purchase Order", readonly=True, copy=False,
        check_company=True, index='btree_not_null',
        help="The contract's commitment in Purchase: one line per item, at "
             "the item's rate. The certificates receive work on it and the "
             "bills are made from it.")

    # What was committed, certified, billed and paid. Not stored: they follow
    # the bills and payments, which change without the contract being written.
    amount_committed = fields.Monetary(
        string="Committed", compute='_compute_payment_figures',
        currency_field='currency_id',
        help="What was agreed with the subcontractor: the contract total, VAT "
             "included. A rate only contract agreed no total, so it shows 0.")
    amount_certified_net = fields.Monetary(
        string="Certified Net", compute='_compute_payment_figures',
        currency_field='currency_id',
        help="The net payable, VAT included, of the approved payment "
             "certificates, advance and retention release certificates "
             "among them: what the subcontractor is owed so far.")
    amount_billed = fields.Monetary(
        string="Billed", compute='_compute_payment_figures',
        currency_field='currency_id',
        help="The posted vendor bills made from the approved certificates, "
             "VAT included, less the posted credit notes made from them or "
             "reversing them.")
    amount_paid = fields.Monetary(
        string="Paid", compute='_compute_payment_figures',
        currency_field='currency_id',
        help="How much of those bills was paid so far.")
    amount_to_pay = fields.Monetary(
        string="To Pay", compute='_compute_payment_figures',
        currency_field='currency_id',
        help="Billed less paid: what is still due on the posted bills.")
    amount_certified_unbilled = fields.Monetary(
        string="Certified, Not Billed", compute='_compute_payment_figures',
        currency_field='currency_id',
        help="The net payable of the approved certificates that have no "
             "posted bill yet.")

    # ------------------------------------------------------------------
    # buttons
    # ------------------------------------------------------------------
    def action_create_purchase_order(self):
        """Make the contract's purchase order, or open the one it has."""
        if not self.env.user.has_group('purchase.group_purchase_user'):
            raise AccessError(self.env._(
                "Only a purchase user can raise the purchase order of a "
                "subcontract."))
        self = self.with_context(**SILENT_CONTEXT)
        for contract in self:
            contract._construction_ensure_purchase_order()
        if len(self) == 1:
            return self.action_open_purchase_order()
        return True

    def action_open_purchase_order(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Purchase Order"),
            'res_model': 'purchase.order',
            'res_id': self.purchase_order_id.id,
            'view_mode': 'form',
        }

    @api.depends('amount_total', 'contract_type')
    def _compute_payment_figures(self):
        """The money figures of every contract in self, in two reads.

        Read as the system: a contract's figures are the same for whoever may
        read the contract, and the accountant's rights on bills and
        certificates are not the reader's.
        """
        contracts = self.filtered('id')
        figures = defaultdict(lambda: defaultdict(float))
        if contracts:
            certificates = self.env['construction.request'].sudo().search_read(
                [('contract_id', 'in', contracts.ids),
                 ('type_code', '=', 'SPC'), ('state', '=', 'approved')],
                ['contract_id', 'certificate_net'])
            owner = {c['id']: c['contract_id'][0] for c in certificates}
            net = {c['id']: c['certificate_net'] for c in certificates}
            # A credit note made by reversing a bill does not carry the
            # certificate (the field is not copied): it is found through the
            # bill it reverses. Netting it against the bill also nets the
            # reconciliation between the two, which is not a payment.
            moves = self.env['account.move'].sudo().search(
                [('state', '=', 'posted'),
                 ('move_type', 'in', ('in_invoice', 'in_refund')),
                 '|', ('construction_request_id', 'in', list(owner)),
                 ('reversed_entry_id.construction_request_id', 'in', list(owner))])
            billed = defaultdict(float)
            for move in moves:
                request_id = (move.construction_request_id
                              or move.reversed_entry_id.construction_request_id).id
                figure = figures[owner[request_id]]
                sign = 1.0 if move.move_type == 'in_invoice' else -1.0
                figure['billed'] += sign * move.amount_total
                figure['paid'] += sign * (
                    move.amount_total - move.amount_residual)
                billed[request_id] += sign * move.amount_total
            for request_id, contract_id in owner.items():
                figures[contract_id]['certified'] += net[request_id]
                # billed and credited back in full: not billed
                if billed[request_id] < 0.005:
                    figures[contract_id]['unbilled'] += net[request_id]
        for contract in self:
            figure = figures[contract.id]
            contract.amount_committed = (
                0.0 if contract.contract_type == 'rate_only'
                else contract.amount_total)
            contract.amount_certified_net = figure['certified']
            contract.amount_billed = figure['billed']
            contract.amount_paid = figure['paid']
            contract.amount_to_pay = figure['billed'] - figure['paid']
            contract.amount_certified_unbilled = figure['unbilled']

    def _construction_close_blockers(self):
        """Approved certificates whose bill is not posted."""
        lines = super()._construction_close_blockers()
        approved = self.env['construction.request'].sudo().search(
            [('contract_id', '=', self.id), ('type_code', '=', 'SPC'),
             ('state', '=', 'approved')])
        if approved:
            billed = self.env['account.move'].sudo().search(
                [('construction_request_id', 'in', approved.ids),
                 ('move_type', '=', 'in_invoice'), ('state', '=', 'posted')]
            ).construction_request_id
            unbilled = approved - billed
            if unbilled:
                lines.append(self.env._(
                    "Approved certificates without a posted bill: %s",
                    ", ".join(unbilled.mapped('display_name'))))
        return lines

    # ------------------------------------------------------------------
    # the order itself
    # ------------------------------------------------------------------
    def _construction_ensure_purchase_order(self):
        """The contract's purchase order, made if missing and completed.

        Reached from the contract's button by a purchase user, and from a
        certificate's Create Bill by an accountant, who has no right to create
        purchase orders and usually none to write on contracts. The order is
        made from the contract's own items and nothing typed by the user, so
        it is made as the system: the narrowest thing that lets the
        accountant bill a certificate whose contract nobody ordered yet.
        Everything it touches is checked against the contract's company.
        """
        self.ensure_one()
        if self.state not in ('approved', 'running'):
            raise UserError(self.env._(
                "%s is not approved. Only an approved or running contract "
                "gets a purchase order.", self.display_name))
        contract = self.sudo().with_company(self.company_id)
        order = contract.purchase_order_id
        if order and order.state == 'cancel':
            raise UserError(self.env._(
                "The purchase order %(order)s of %(contract)s is cancelled. "
                "Set it back to draft and confirm it rather than raising a "
                "second one for the same work.",
                order=order.name, contract=self.display_name))
        items = contract.item_ids
        if not items:
            raise UserError(self.env._(
                "%s has no bill of quantities, so there is nothing to put on "
                "a purchase order.", self.display_name))
        missing = items - order.order_line.construction_item_id
        if not order:
            order = order.create(contract._construction_purchase_order_values(missing))
            order.button_confirm()
            # Not tracked, so the contract's chatter stays as it was: the
            # order shows on the contract's own button.
            contract.purchase_order_id = order
        elif missing:
            order.write({'order_line': [
                Command.create(vals)
                for vals in contract._construction_purchase_line_values(missing)]})
        return order.with_env(self.env)

    def _construction_purchase_order_values(self, items):
        self.ensure_one()
        # The first agreement raised on the contract: the call-off, which
        # the order is the purchase side of. A contract with none still gets
        # its order; the agreement is a document of its own.
        agreement = self.env['purchase.requisition'].search(
            [('construction_subcontract_id', '=', self.id),
             ('company_id', '=', self.company_id.id)],
            order='id', limit=1)
        values = {
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'currency_id': self.currency_id.id,
            'origin': self.name,
            'partner_ref': self.quotation_ref or False,
            'project_id': self.project_id.id,
            'requisition_id': agreement.id,
            'construction_subcontract_id': self.id,
            'order_line': [Command.create(vals)
                           for vals in self._construction_purchase_line_values(items)],
        }
        receipts = self._construction_store_receipt_type()
        if receipts:
            values['picking_type_id'] = receipts.id
        return values

    def _construction_store_receipt_type(self):
        """The Receipts of the site store of the contract's project, or none.

        A site store is a warehouse whose stock location names the project
        (Project, which Construction Store adds to a location), in the contract's
        company. The order's lines are services, so nothing is ever received
        through it; the order still names the job's store as its Deliver To,
        as the job's other orders do, instead of the company's first
        warehouse. Without Construction Store, or when the project has no store of
        that company, Odoo's default stays.
        """
        self.ensure_one()
        PickingType = self.env['stock.picking.type']
        if ('picking_type_id' not in self.env['purchase.order']
                or 'construction_project_id' not in self.env['stock.location']
                or not self.project_id):
            return PickingType
        store = self.env['stock.warehouse'].search([
            ('lot_stock_id.construction_project_id', '=', self.project_id.id),
            ('company_id', '=', self.company_id.id),
        ], order='id', limit=1)
        return store.in_type_id

    def _construction_purchase_line_values(self, items):
        """One order line per item: what it is, how much, at what rate."""
        self.ensure_one()
        generic = self.env.ref('construction_requests_purchase.product_subcontract_work')
        taxes = self._construction_vat_taxes()
        analytic = self._construction_analytic_distribution()
        outside = self._construction_certified_outside_order()
        values = []
        for item in items:
            values.append({
                'product_id': item._construction_purchase_product(generic).id,
                'name': item.name,
                # A rate only contract agreed no quantities: the line is the
                # rate, and what is received on it is what is paid for.
                'product_qty': self._construction_ordered_quantity(item, outside),
                'price_unit': item.unit_price,
                'tax_ids': [Command.set(taxes.ids)],
                'analytic_distribution': analytic,
                'construction_item_id': item.id,
            })
        return values

    def _construction_ordered_quantity(self, item, outside):
        """What is still to come of an item: its quantity less work done.

        Work certified and billed by hand before the order existed is done and
        paid, so ordering the full quantity would show it as still to come and
        overstate the commitment. A rate only contract agreed no quantities:
        the line is the rate, and what is received on it is what is paid for.
        """
        self.ensure_one()
        if self.contract_type == 'rate_only':
            return 0.0
        return max(item.quantity - outside.get(item.id, 0.0), 0.0)

    def _construction_certified_outside_order(self):
        """Per item, the quantity of approved certificates billed by hand.

        Only certificates with a posted vendor bill none of whose lines is on
        a purchase line count: a bill made by the button receives its quantity
        on the order, so it is already counted there. A draft or cancelled
        bill is not a billed certificate. Counted in the same equivalent
        quantity the bill receives (quantity x billed % / 100 / P).
        """
        self.ensure_one()
        certificates = self.env['construction.request'].search([
            ('contract_id', '=', self.id), ('type_code', '=', 'SPC'),
            ('state', '=', 'approved')])
        outside = defaultdict(float)
        if not certificates:
            return outside
        bills = self.env['account.move'].search([
            ('construction_request_id', 'in', certificates.ids),
            ('move_type', '=', 'in_invoice'), ('state', '=', 'posted')])
        by_hand = bills.filtered(
            lambda bill: not bill.invoice_line_ids.purchase_line_id
        ).construction_request_id
        for certificate in by_hand:
            share = certificate._construction_work_share(self)
            for line in certificate.certificate_line_ids:
                if (line.item_id and not line.is_retention_release
                        and not line.is_advance_payment):
                    outside[line.item_id.id] += certificate._construction_equivalent_quantity(
                        line, share)
        return outside

    def _construction_analytic_distribution(self):
        """The project's analytic accounts, all of them, at 100%.

        Read off the project the way Odoo's own project purchase does it, so
        the subcontract costs land on the job whatever its plans are.
        """
        self.ensure_one()
        return self.project_id._get_analytic_distribution() or False

    def _construction_vat_taxes(self):
        """The purchase tax the contract's VAT is charged at, or none.

        The contract agrees a VAT rate, not a tax record, so the tax is looked
        up: the company's default purchase tax when it is at that rate, else
        the first purchase tax of the company at that rate that is not
        included in the price. A contract without VAT gets none.
        """
        self.ensure_one()
        Tax = self.env['account.tax']
        if not self.vat_applicable or not self.vat_percent:
            return Tax
        company = self.company_id

        def at_rate(tax):
            return (tax.type_tax_use == 'purchase'
                    and tax.amount_type == 'percent'
                    and not tax.price_include
                    and abs(tax.amount - self.vat_percent) < 0.0001)

        default = company.account_purchase_tax_id
        if default and at_rate(default):
            return default
        tax = Tax.search([
            ('company_id', 'parent_of', company.ids),
            ('type_tax_use', '=', 'purchase'),
            ('amount_type', '=', 'percent'),
            ('amount', '=', self.vat_percent),
        ], order='sequence, id').filtered(at_rate)[:1]
        if not tax:
            raise UserError(self.env._(
                "%(contract)s charges VAT at %(rate)s%%, and %(company)s has no "
                "purchase tax at that rate. Create it in Accounting before "
                "ordering or billing the contract.",
                contract=self.display_name, rate=self.vat_percent,
                company=company.name))
        return tax


class ConstructionSubcontractItem(models.Model):
    _inherit = 'construction.subcontract.item'

    def _construction_purchase_product(self, generic):
        """The product an item is ordered as.

        The item's own product when it is a service billed on what is
        received - which is how every certificate bills - and otherwise the
        one "Subcontract Work" service. A stocked or ordered-quantity product
        would bill what was ordered, not what was certified.
        """
        self.ensure_one()
        template = self.product_id
        if (template and template.type == 'service'
                and template.purchase_method == 'receive'
                and template.product_variant_id):
            return template.product_variant_id
        return generic
