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
into a field called Net Payable.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError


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
    certificate_retention = fields.Monetary(
        string="Retention", compute='_compute_certificate', store=True)
    certificate_advance_recovery = fields.Monetary(
        string="Advance Recovered", compute='_compute_certificate', store=True)
    # A penalty is a decision somebody makes on the certificate, not a rate on
    # the contract, so it is entered here - with the reason, because a
    # deduction a subcontractor cannot see the reason for is a phone call.
    has_penalty = fields.Boolean(string="Penalty")
    certificate_penalty = fields.Monetary(string="Penalty Amount")
    penalty_reason = fields.Char(string="Penalty Reason")

    certificate_subtotal = fields.Monetary(
        string="Sub Total", compute='_compute_certificate', store=True)
    certificate_vat = fields.Monetary(
        string="VAT", compute='_compute_certificate', store=True)
    certificate_net = fields.Monetary(
        string="Net Payable", compute='_compute_certificate', store=True,
        tracking=True)

    @api.depends('certificate_line_ids.amount',
                 'certificate_line_ids.is_advance_payment',
                 'contract_id.has_retention',
                 'contract_id.retention_percent', 'contract_id.has_advance',
                 'contract_id.advance_recovery_percent',
                 'contract_id.vat_applicable', 'contract_id.vat_percent',
                 'has_penalty', 'certificate_penalty')
    def _compute_certificate(self):
        """The same order the certificates have always been read in.

        Work done, less the retention, less the advance recovery, less any
        penalty - that is the sub total - and the VAT on top of it. Every one
        of these is computed, never typed.
        """
        for request in self:
            gross = sum(request.certificate_line_ids.mapped('amount'))
            contract = request.contract_id
            # A certificate drawing the advance has nothing held back and
            # nothing recovered. The money is being handed over, not earned:
            # retaining ten per cent of an advance, and recovering the advance
            # out of itself, are both the same money twice.
            drawing_advance = any(
                request.certificate_line_ids.mapped('is_advance_payment'))
            retention = (gross * contract.retention_percent / 100.0
                         if contract.has_retention and not drawing_advance
                         else 0.0)
            advance = (gross * contract.advance_recovery_percent / 100.0
                       if contract.has_advance and not drawing_advance
                       else 0.0)
            penalty = request.certificate_penalty if request.has_penalty else 0.0
            subtotal = gross - retention - advance - penalty
            vat = (subtotal * contract.vat_percent / 100.0
                   if contract.vat_applicable else 0.0)
            request.certificate_gross = gross
            request.certificate_retention = retention
            request.certificate_advance_recovery = advance
            request.certificate_subtotal = subtotal
            request.certificate_vat = vat
            request.certificate_net = subtotal + vat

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
            if request.type_code == 'SPC' and not request.certificate_date:
                request.certificate_date = fields.Date.context_today(request)
        return super().action_submit()


class ConstructionRequestCertificateLine(models.Model):
    _name = 'construction.request.certificate.line'
    _description = "Payment Certificate Line"
    _order = 'request_id, sequence, id'

    request_id = fields.Many2one(
        'construction.request', string="Certificate", required=True,
        ondelete='cascade', index=True,
    )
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

    @api.depends('claim_ids.quantity', 'pieces_per_unit')
    def _compute_quantity(self):
        for line in self:
            pieces = sum(line.claim_ids.mapped('quantity'))
            # A factor of zero is somebody clearing the field rather than
            # meaning anything by it; dividing by it would lose the line.
            line.quantity = (pieces / line.pieces_per_unit
                             if line.pieces_per_unit else pieces)

    @api.depends('quantity', 'unit_price')
    def _compute_amount(self):
        for line in self:
            line.amount = line.quantity * line.unit_price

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
    _description = "Payment Certificate Sector Claim"
    _order = 'line_id, sequence, id'

    line_id = fields.Many2one(
        'construction.request.certificate.line', string="Line", required=True,
        ondelete='cascade', index=True,
    )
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
             "was agreed at.",
    )

    @api.depends('sector_id', 'quantity')
    def _compute_before(self):
        for claim in self:
            if not claim.sector_id:
                claim.quantity_certified_before = 0.0
                claim.over_claimed = False
                continue
            others = self.search([
                ('sector_id', '=', claim.sector_id.id),
                ('state', 'not in', ('draft', 'rejected', 'cancelled')),
                ('id', '!=', claim._origin.id or 0),
            ])
            before = sum(others.mapped('quantity'))
            claim.quantity_certified_before = before
            claim.over_claimed = (
                before + claim.quantity > claim.sector_id.quantity + 0.001)

    @api.onchange('sector_id')
    def _onchange_sector_id(self):
        for claim in self:
            if claim.sector_id and not claim.name:
                claim.name = claim.sector_id.name
