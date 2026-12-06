# -*- coding: utf-8 -*-
"""Closing a contract with work or money still open on it, knowingly."""
from odoo import fields, models


class ConstructionSubcontractClose(models.TransientModel):
    _name = 'construction.subcontract.close'
    _description = "Close a Subcontract with Work or Money Open"

    contract_ids = fields.Many2many(
        'construction.subcontract', string="Contracts", readonly=True)
    open_items = fields.Text(string="Still Open", readonly=True)

    def action_close_anyway(self):
        """Close as it is: the contract's own Close decides who may."""
        self.ensure_one()
        self.contract_ids.with_context(construction_close_confirmed=True).action_close()
        return {'type': 'ir.actions.act_window_close'}
