# -*- coding: utf-8 -*-
"""Which material request this order answers, and which subcontract it commits."""
from odoo import fields, models

# The context the contract's purchase order and a certificate's bill are made
# under: nobody is told, nothing is written in a chatter. The documents are
# raised from data that already exists, so the messages Odoo adds ("created
# from ...", "received quantity updated", "assigned to you") only repeat it.
SILENT_KEY = 'construction_silent_documents'
SILENT_CONTEXT = {
    SILENT_KEY: True,
    'mail_create_nolog': True,
    'mail_create_nosubscribe': True,
    'mail_notrack': True,
    'tracking_disable': True,
    'mail_auto_subscribe_no_notify': True,
    # An activity the customer's automations schedule on the document (a
    # "Check & Review" To-Do) stays, as it is the review step; only the
    # "has just assigned you" notice is left out.
    'mail_activity_quick_update': True,
}


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    construction_request_id = fields.Many2one(
        'construction.request', string="Material Request", index=True, copy=False,
        domain="[('type_code', '=', 'MR')]", tracking=True,
        help="The approved material request this order was raised against.",
    )
    construction_request_project_id = fields.Many2one(
        related='construction_request_id.project_id', string="Request Project", readonly=True)

    # The part of the job the order is for. The same sector name can occur in
    # more than one project, and a purchase order carries no project to
    # disambiguate it with, so it is kept as a name, which is what the accounts
    # department reads it as.
    construction_sector = fields.Char(
        string="Sector", help="The part of the works this order is for, as the "
                              "material request stated it.")

    # The kind of goods is a product category, which carries the expense
    # account it is booked to; the order names the category.
    construction_material_category_id = fields.Many2one(
        'product.category', string="Type of Material", index=True,
        help="The kind of goods this order is for, as the material request "
             "classed it.")

    # The subcontract this order is the commitment of. Set when the contract
    # raises it, never typed: the contract holds the order in return.
    construction_subcontract_id = fields.Many2one(
        'construction.subcontract', string="Subcontract", index='btree_not_null',
        copy=False, readonly=True,
        help="The subcontract whose items this order commits.")

    def _add_supplier_to_product(self):
        # Confirming an order writes the vendor and the line's price onto the
        # product as a vendor price. A subcontract's rates live on the
        # contract, and the "Subcontract Work" service is every
        # subcontractor's: a price there would offer one contract's rate to
        # the next order of somebody else.
        return super(PurchaseOrder, self.filtered(
            lambda order: not order.construction_subcontract_id))._add_supplier_to_product()

    def message_post(self, **kwargs):
        # "Extra line with ..." when the button adds an item to the order that
        # is already confirmed.
        if self.env.context.get(SILENT_KEY):
            return self.env['mail.message']
        return super().message_post(**kwargs)

    def message_post_with_source(self, *args, **kwargs):
        # Odoo posts "created from ..." on an order raised from an agreement,
        # and the received-quantity note, whatever the context says.
        if self.env.context.get(SILENT_KEY):
            return self.env['mail.message']
        return super().message_post_with_source(*args, **kwargs)


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # Which item of the contract this line orders: what a certificate line
    # finds it by when the work it certifies is received.
    construction_item_id = fields.Many2one(
        'construction.subcontract.item', string="Subcontract Item",
        index='btree_not_null', copy=False, readonly=True)

    def _track_qty_received(self, new_qty):
        if self.env.context.get(SILENT_KEY):
            return
        return super()._track_qty_received(new_qty)
