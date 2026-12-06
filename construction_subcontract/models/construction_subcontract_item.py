# -*- coding: utf-8 -*-
"""A line of the bill of quantities: what is being done, how much, at what rate.

An item belongs to a contract, and the contractor and the project are read from
it, so two contracts with the same subcontractor on the same project never
share their bill of quantities.

The unit stays the five words the certificates are printed with - NOS., m³, m²,
L.m and lump sum - rather than being forced into uom.uom. Four of them map, and
"lump sum" is not a unit of anything; a certificate that prints Units where it
used to print L.S is a certificate somebody queries.
"""
from odoo import api, fields, models


class ConstructionSubcontractItem(models.Model):
    _name = 'construction.subcontract.item'
    _description = "Subcontract Item"
    _order = 'contract_id, sequence, id'

    contract_id = fields.Many2one(
        'construction.subcontract', string="Contract", required=True,
        ondelete='cascade', index=True,
    )
    sequence = fields.Integer(string="Sequence", default=10)
    reference = fields.Char(string="Ref. No.")

    # read from the contract rather than typed again on every line
    partner_id = fields.Many2one(related='contract_id.partner_id', store=True, index=True)
    project_id = fields.Many2one(related='contract_id.project_id', store=True, index=True)
    company_id = fields.Many2one(related='contract_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='contract_id.currency_id')
    state = fields.Selection(related='contract_id.state', store=True, index=True)
    contract_type = fields.Selection(related='contract_id.contract_type')

    name = fields.Char(string="Description", required=True)
    scope_description = fields.Char(string="Scope Description")
    product_id = fields.Many2one(
        'product.template', string="Item",
        help="Optional. Used where the work maps onto something in the "
             "catalogue.",
    )

    unit = fields.Selection(
        [
            ('nos', "NOS."),
            ('cum', "m³"),
            ('sqm', "m²"),
            ('lm', "L.m"),
            ('ls', "L.S"),
        ],
        string="Unit", required=True, default='nos',
    )
    quantity = fields.Float(string="Quantity", digits='Product Unit of Measure')
    unit_price = fields.Monetary(string="Unit Price", required=True)
    amount = fields.Monetary(
        string="Amount", compute='_compute_amount', store=True,
    )

    account_id = fields.Many2one(
        'account.account', string="Expense Account",
        domain="[('company_ids', 'in', company_id)]",
        help="Where the cost of this item is posted when a certificate for it "
             "is billed.",
    )
    sector_ids = fields.One2many(
        'construction.subcontract.sector', 'item_id', string="Sectors")
    quantity_in_sectors = fields.Float(
        string="Split Across Sectors", compute='_compute_sector_totals',
        digits='Product Unit of Measure',
        help="What the sectors add up to. It should be the item's quantity, "
             "and the form says so when it is not.",
    )
    quantity_certified = fields.Float(
        string="Certified", compute='_compute_sector_totals',
        digits='Product Unit of Measure',
    )

    outside_boq = fields.Boolean(
        string="Outside BOQ", copy=True,
        help="The item is not in the bill of quantities (preliminaries, "
             "temporary works...), so it needs no BOQ item.",
    )
    active = fields.Boolean(string="Active", default=True)

    @api.depends('sector_ids.quantity', 'sector_ids.quantity_certified')
    def _compute_sector_totals(self):
        for item in self:
            item.quantity_in_sectors = sum(item.sector_ids.mapped('quantity'))
            item.quantity_certified = sum(
                item.sector_ids.mapped('quantity_certified'))

    @api.depends('quantity', 'unit_price', 'contract_id.contract_type')
    def _compute_amount(self):
        for item in self:
            # A rate only item is agreed at its price alone; whatever was
            # typed as a quantity is not an amount of the contract.
            item.amount = (
                0.0 if item.contract_id.contract_type == 'rate_only'
                else item.quantity * item.unit_price)

    @api.depends('reference', 'name')
    def _compute_display_name(self):
        for item in self:
            if item.reference:
                item.display_name = "%s - %s" % (item.reference, item.name or '')
            else:
                item.display_name = item.name or ''

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for item in self:
            if item.product_id and not item.name:
                item.name = item.product_id.display_name
