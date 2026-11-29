# -*- coding: utf-8 -*-
"""Where an item's quantity actually is: a floor, a block, a stage of the work.

An item says three thousand metres of conduit. A sector says four hundred of
them are on the second floor of block B, and that is what a certificate claims
against - never the item as a whole. There is one per item per place; the
contractor, the project and the scope are read off the item.

What is certified against a sector is worked out from the certificates, not
typed. The percentage done is derived from it, never kept beside it.
"""
from odoo import api, fields, models


class ConstructionSubcontractWork(models.Model):
    _name = 'construction.subcontract.work'
    _description = "Subcontract Work Category"
    _order = 'sequence, name'

    name = fields.Char(string="Work", required=True, translate=True)
    sequence = fields.Integer(string="Sequence", default=10)
    active = fields.Boolean(string="Active", default=True)
    description = fields.Char(string="Description")

    _name_unique = models.Constraint(
        'UNIQUE(name)', "That work category already exists.")


class ConstructionSubcontractSector(models.Model):
    _name = 'construction.subcontract.sector'
    _description = "Subcontract Sector"
    _order = 'item_id, sequence, id'
    _rec_names_search = ['name', 'reference']

    item_id = fields.Many2one(
        'construction.subcontract.item', string="Item", required=True,
        ondelete='cascade', index=True,
    )
    # off the item, off its contract - not copied onto every row
    contract_id = fields.Many2one(
        related='item_id.contract_id', store=True, index=True)
    partner_id = fields.Many2one(related='item_id.partner_id', store=True, index=True)
    project_id = fields.Many2one(related='item_id.project_id', store=True, index=True)
    company_id = fields.Many2one(related='item_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='item_id.currency_id')
    unit = fields.Selection(related='item_id.unit')
    contract_type = fields.Selection(related='contract_id.contract_type')

    sequence = fields.Integer(string="Sequence", default=10)
    reference = fields.Char(string="Ref. No.")
    name = fields.Char(string="Sector", required=True)
    work_id = fields.Many2one(
        'construction.subcontract.work', string="Work", index=True,
        help="The kind of work this part of the item is.",
    )

    quantity = fields.Float(
        string="Quantity", required=True, digits='Product Unit of Measure',
        help="How much of the item's quantity is in this sector.",
    )
    # Its own rate, defaulting to the item's. A sector is sometimes agreed at a
    # different rate from the item it belongs to.
    unit_price = fields.Monetary(string="Unit Price")
    factor = fields.Float(
        string="Factor", default=1.0,
        help="Multiplies the amount. One unless the sector is agreed at a "
             "proportion of the rate.",
    )
    amount = fields.Monetary(
        string="Amount", compute='_compute_amount', store=True)

    # ------------------------------------------------------------------
    # what has been certified, which is arithmetic and not a field somebody
    # keeps up to date
    # ------------------------------------------------------------------
    quantity_certified = fields.Float(
        string="Certified", compute='_compute_certified',
        digits='Product Unit of Measure',
        help="How much of this sector has been claimed on payment "
             "certificates.",
    )
    quantity_remaining = fields.Float(
        string="Remaining", compute='_compute_certified',
        search='_search_quantity_remaining',
        digits='Product Unit of Measure',
    )
    # aggregator, not group_operator: 19 renamed it. A percentage summed down a
    # column is a number that means nothing, so it does not aggregate.
    percent_done = fields.Float(
        string="% Done", compute='_compute_certified', aggregator=None)

    active = fields.Boolean(string="Active", default=True)

    @api.depends('quantity', 'unit_price', 'factor', 'contract_id.contract_type')
    def _compute_amount(self):
        for sector in self:
            sector.amount = (
                0.0 if sector.contract_id.contract_type == 'rate_only'
                else sector.quantity * sector.unit_price * (sector.factor or 1.0))

    def _certified_quantities(self):
        """How much of each sector is claimed, keyed by sector id.

        Nothing certifies anything on its own: payment certificates are raised
        as requests, and this module does not know what a request is. The
        bridge that knows both answers this properly. Returning nothing here
        means a subcontract installed by itself shows what was agreed and
        nothing claimed, which is true.
        """
        return {}

    @api.depends('quantity', 'contract_id.contract_type')
    def _compute_certified(self):
        claimed = self._certified_quantities()
        for sector in self:
            done = claimed.get(sector.id, 0.0)
            sector.quantity_certified = done
            # On a rate only contract the sector's quantity is not a limit:
            # there is nothing remaining of it and no percentage of it done.
            if sector.contract_id.contract_type == 'rate_only':
                sector.quantity_remaining = 0.0
                sector.percent_done = 0.0
                continue
            sector.quantity_remaining = sector.quantity - done
            sector.percent_done = (
                100.0 * done / sector.quantity if sector.quantity else 0.0)

    def _search_quantity_remaining(self, operator, value):
        """Search on what is left, which is not a column.

        Neither what is certified nor what is left is stored: both are the
        arithmetic of the certificates, and storing them would let two numbers
        for the same thing disagree. So the search is done here, in Python,
        over the sectors that exist. This is a filter somebody clicks, not
        something in a loop.
        """
        if operator not in ('=', '!=', '<', '<=', '>', '>='):
            raise NotImplementedError(self.env._(
                "Remaining quantity cannot be searched with %s.", operator))
        compare = {
            '=': lambda a, b: a == b, '!=': lambda a, b: a != b,
            '<': lambda a, b: a < b, '<=': lambda a, b: a <= b,
            '>': lambda a, b: a > b, '>=': lambda a, b: a >= b,
        }[operator]
        sectors = self.search([])
        return [('id', 'in', [s.id for s in sectors
                              if compare(s.quantity_remaining, value)])]

    @api.onchange('item_id')
    def _onchange_item_id(self):
        for sector in self:
            if sector.item_id and not sector.unit_price:
                sector.unit_price = sector.item_id.unit_price

    @api.depends('reference', 'name')
    def _compute_display_name(self):
        for sector in self:
            if sector.reference:
                sector.display_name = "%s - %s" % (sector.reference, sector.name or '')
            else:
                sector.display_name = sector.name or ''
