# -*- coding: utf-8 -*-
"""What is bought straight for the job, charged to the BOQ item it is for.

A service, or a consumable that never goes on a shelf, is never issued from a
store, so the store cannot say what it was used for. The buyer can: the order
line names the BOQ item, and the receipt and the vendor bill carry it on.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # The order's project, readable by a buyer who is not a project user, so
    # the line can be offered the items of that project's bill.
    construction_boq_project_id = fields.Many2one(
        related='order_id.project_id', string="BOQ Project",
    )
    construction_boq_line_id = fields.Many2one(
        'construction.boq.line', string="BOQ Item", index='btree_not_null', copy=True,
        ondelete='restrict',
        domain="[('project_id', '=', construction_boq_project_id), "
               "('display_type', '=', False), ('state', '=', 'approved')]",
        help="The item of the project's approved bill of quantities this line "
             "is bought for. Set the project on the order to choose one. The "
             "receipt and the vendor bill carry it.",
    )

    @api.constrains('construction_boq_line_id')
    def _check_construction_boq_line_project(self):
        for line in self:
            item = line.construction_boq_line_id.sudo()
            project = line.order_id.project_id
            if item and project and item.project_id != project:
                raise ValidationError(self.env._(
                    "%(item)s is an item of %(other)s, and %(order)s is for "
                    "%(project)s.",
                    item=item.display_name,
                    other=item.project_id.display_name,
                    order=line.order_id.display_name,
                    project=project.sudo().display_name))

    def _prepare_stock_move_vals(self, picking, price_unit, product_uom_qty, product_uom):
        vals = super()._prepare_stock_move_vals(
            picking, price_unit, product_uom_qty, product_uom)
        if self.construction_boq_line_id:
            vals['construction_boq_line_id'] = self.construction_boq_line_id.id
        return vals

    def _prepare_account_move_line(self, move=False):
        vals = super()._prepare_account_move_line(move=move)
        if self.construction_boq_line_id:
            vals['construction_boq_line_id'] = self.construction_boq_line_id.id
        return vals
