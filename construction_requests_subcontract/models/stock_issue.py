# -*- coding: utf-8 -*-
"""Materials issued to a subcontractor, so the certificate can deduct them.

A site store hands cement or cable to a subcontractor whose contract is priced
without it. The picking says which contract the issue is for; its destination
location carries the account the cost goes to ("Materials recoverable from
subcontractors"), so the stock entry is Odoo's own. The payment certificate then
deducts what the issues cost, and the move remembers which certificate did, so
the same issue is never deducted twice.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    construction_subcontract_id = fields.Many2one(
        'construction.subcontract', string="Issued to Subcontract", index=True,
        copy=False,
        compute='_compute_construction_subcontract_id', store=True, readonly=False,
        domain="[('company_id', '=', company_id), "
               "('state', 'in', ('approved', 'running'))]",
        help="The subcontract whose payment certificate deducts what this "
             "issue cost. A return takes the subcontract of the issue it "
             "returns.")

    @api.depends('return_id')
    def _compute_construction_subcontract_id(self):
        for picking in self:
            picking.construction_subcontract_id = (
                picking.return_id.construction_subcontract_id
                or picking.construction_subcontract_id)

    @api.constrains('construction_subcontract_id', 'company_id')
    def _check_construction_subcontract_company(self):
        # Stock pickings are not company-checked automatically.
        for picking in self.sudo():
            contract = picking.construction_subcontract_id
            if contract and contract.company_id != picking.company_id:
                raise ValidationError(self.env._(
                    "%(picking)s belongs to %(company)s, and the subcontract "
                    "%(contract)s to another company.",
                    picking=picking.display_name,
                    company=picking.company_id.name,
                    contract=contract.display_name))

    def write(self, vals):
        if 'construction_subcontract_id' in vals:
            # A certificate that deducted this issue is signed: moving the
            # issue to another contract would leave it deducted from the wrong
            # subcontractor.
            deducted = self.env['stock.move'].sudo().search_count([
                ('picking_id', 'in', self.filtered(
                    lambda p: p.construction_subcontract_id.id
                    != vals['construction_subcontract_id']).ids),
                ('construction_certificate_id', '!=', False)], limit=1)
            if deducted:
                raise UserError(self.env._(
                    "A payment certificate has already deducted this issue "
                    "from its subcontractor. Reset that certificate before "
                    "changing the subcontract."))
        return super().write(vals)


class StockMove(models.Model):
    _inherit = 'stock.move'

    construction_certificate_id = fields.Many2one(
        'construction.request', string="Deducted on Certificate", index=True,
        copy=False, check_company=True, readonly=True,
        help="The payment certificate that deducted this issue from the "
             "subcontractor.")
