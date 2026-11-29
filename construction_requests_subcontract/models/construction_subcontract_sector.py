# -*- coding: utf-8 -*-
"""Answering the question the subcontract module leaves open.

construction.subcontract.sector._certified_quantities returns nothing on its own,
because certificates are requests and that module does not know what a request
is. This one does, so it answers it - and the sector's certified quantity, its
remaining quantity and its percentage done all start being true without a line
of the subcontract module changing.
"""
from odoo import api, fields, models


class ConstructionSubcontractSector(models.Model):
    _inherit = 'construction.subcontract.sector'

    claim_ids = fields.One2many(
        'construction.request.certificate.claim', 'sector_id', string="Claims",
        readonly=True,
    )

    def _certified_quantities(self):
        """How much of each of these sectors is claimed on a live certificate.

        A draft certificate does not count - it is somebody typing - and
        neither does a rejected or cancelled one. Everything from the project
        review onwards does, because from that point the claim is in the
        approval chain and the next certificate must not claim it again.

        A claim counts by its billed share (quantity x the line's billed
        percentage), so instalments of one line are not added up as if each
        had billed the whole quantity.

        One read_group rather than a query per sector: this is computed whenever
        a list of them is opened.
        """
        if not self.ids:
            return {}
        rows = self.env['construction.request.certificate.claim'].sudo()._read_group(
            [('sector_id', 'in', self.ids),
             ('state', 'not in', ('draft', 'rejected', 'cancelled'))],
            groupby=['sector_id'],
            aggregates=['quantity_billed:sum'],
        )
        return {sector.id: total for sector, total in rows}

    @api.depends('claim_ids.quantity_billed', 'claim_ids.state')
    def _compute_certified(self):
        # The same computation, with the dependency the bridge can see: a claim
        # changing, or a certificate moving out of draft, now recomputes the
        # sector rather than leaving a stale number on the screen.
        return super()._compute_certified()
