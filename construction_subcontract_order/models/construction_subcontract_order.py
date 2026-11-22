# -*- coding: utf-8 -*-
"""An order called off a subcontract: the LPO stage, and the purchase order.

An order holds four things: which subcontract, which project, one purchase
order, and where it has got to. It is not a second contract. It is a call-off:
a framework subcontract, and the orders raised against it. Nothing is copied down
from the contract that can be read from it, and no total is stored that can be
worked out.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class ConstructionSubcontractOrder(models.Model):
    _name = 'construction.subcontract.order'
    _description = "Subcontract Order"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(
        string="Reference", required=True, copy=False, readonly=True,
        default=lambda self: self.env._("New"), tracking=True,
    )
    description = fields.Char(
        string="Description", tracking=True,
        help="What is being ordered under the contract.",
    )
    contract_id = fields.Many2one(
        'construction.subcontract', string="Subcontract", index=True, tracking=True,
        ondelete='restrict',
        help="The framework this order is called off. It is not required, "
             "but an order without one has no agreed rates behind it.",
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        tracking=True, ondelete='restrict',
    )
    partner_id = fields.Many2one(
        'res.partner', string="Subcontractor",
        compute='_compute_partner_id', store=True, readonly=False,
        index=True, tracking=True,
    )
    date = fields.Date(
        string="Date", default=fields.Date.context_today, tracking=True,
    )
    quotation_ref = fields.Char(string="Quotation Ref.")

    state = fields.Selection(
        [
            ('draft', "Draft"),
            ('to_approve', "Sent for LPO"),
            ('approved', "LPO Approved"),
            ('cancelled', "Cancelled"),
        ],
        string="Status", default='draft', required=True, copy=False,
        tracking=True, index=True,
    )

    purchase_order_id = fields.Many2one(
        'purchase.order', string="Purchase Order", copy=False, readonly=True,
        tracking=True,
        help="Made from this order, once, so a second purchase order "
             "cannot be made for the same work.",
    )
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency', string="Currency", required=True,
        default=lambda self: self.env.company.currency_id,
    )
    amount_ordered = fields.Monetary(
        string="Order Value", currency_field='currency_id', tracking=True,
        help="What this call-off is worth. On a new order it is the "
             "purchase order's own total unless somebody says otherwise.",
    )
    amount_purchased = fields.Monetary(
        string="On the Purchase Order", compute='_compute_amount_purchased',
        currency_field='currency_id',
    )
    contract_item_ids = fields.One2many(
        related='contract_id.item_ids', string="Contract Items",
        help="Read from the contract rather than copied onto the order.",
    )
    certificate_ids = fields.One2many(
        'construction.request', 'subcontract_order_id', string="Certificates",
    )
    certificate_count = fields.Integer(
        string="Number of Certificates", compute='_compute_certificates',
    )
    amount_certified = fields.Monetary(
        string="Certified", compute='_compute_certificates',
        currency_field='currency_id',
    )

    note = fields.Html(string="Notes")
    active = fields.Boolean(string="Active", default=True)

    @api.depends('contract_id.partner_id')
    def _compute_partner_id(self):
        for order in self:
            if order.contract_id:
                order.partner_id = order.contract_id.partner_id

    @api.depends('certificate_ids.state', 'certificate_ids.certificate_net')
    def _compute_certificates(self):
        for order in self:
            order.certificate_count = len(order.certificate_ids)
            approved = order.certificate_ids.filtered(
                lambda request: request.state == 'approved')
            order.amount_certified = sum(approved.mapped('certificate_net'))

    def action_open_certificates(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Certificates against %s", self.display_name),
            'res_model': 'construction.request',
            'domain': [('subcontract_order_id', '=', self.id)],
            'context': {'default_subcontract_order_id': self.id},
            'view_mode': 'list,form',
        }

    @api.depends('purchase_order_id.amount_untaxed')
    def _compute_amount_purchased(self):
        for order in self:
            order.amount_purchased = order.purchase_order_id.amount_untaxed

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', self.env._("New")) == self.env._("New"):
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(
                    company_id).next_by_code('construction.subcontract.order') \
                    or self.env._("New")
        return super().create(vals_list)

    @api.depends('name', 'description')
    def _compute_display_name(self):
        for order in self:
            if order.description:
                order.display_name = "%s - %s" % (order.name or '',
                                                  order.description)
            else:
                order.display_name = order.name or ''

    @api.constrains('contract_id', 'project_id')
    def _check_same_project(self):
        for order in self:
            if (order.contract_id and order.contract_id.project_id
                    and order.contract_id.project_id != order.project_id):
                raise ValidationError(self.env._(
                    "%(contract)s is on %(other)s, and this order is on "
                    "%(project)s.",
                    contract=order.contract_id.display_name,
                    other=order.contract_id.project_id.display_name,
                    project=order.project_id.display_name))

    # --- what happens to it -------------------------------------------------

    def action_send_for_lpo(self):
        for order in self:
            if order.state != 'draft':
                raise UserError(self.env._(
                    "%s has already been sent.", order.display_name))
        self.write({'state': 'to_approve'})
        return True

    def action_approve_lpo(self):
        """Approve the order, and make the purchase order if there is not one.

        The items are on the contract; there is nothing to search for.
        """
        for order in self:
            if order.state != 'to_approve':
                raise UserError(self.env._(
                    "%s has not been sent for LPO.", order.display_name))
            if not order.purchase_order_id:
                order.purchase_order_id = order._make_purchase_order()
            order.state = 'approved'
        return True

    def action_reset_to_draft(self):
        self.write({'state': 'draft'})
        return True

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        return True

    def _make_purchase_order(self):
        """One purchase order, its lines taken from the contract's own items."""
        self.ensure_one()
        if not self.partner_id:
            raise UserError(self.env._(
                "%s does not say who it is with.", self.display_name))
        items = self.contract_id.item_ids if self.contract_id else False
        if not items:
            raise UserError(self.env._(
                "%s has no contract items behind it, so there is nothing to "
                "put on a purchase order.", self.display_name))
        analytic = self._analytic_distribution()
        order = self.env['purchase.order'].create({
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'currency_id': self.currency_id.id,
            'partner_ref': self.quotation_ref or self.name,
            'order_line': [
                (0, 0, {
                    'name': item.name or '/',
                    'product_qty': item.quantity or 1.0,
                    'price_unit': item.unit_price,
                    'product_id': item.product_id.product_variant_id.id
                                  if item.product_id else False,
                    'analytic_distribution': analytic or False,
                })
                for item in items
            ],
        })
        order.message_post(body=self.env._(
            "Raised from %s.", self.display_name))
        self.message_post(body=self.env._(
            "Purchase order %s made.", order.name))
        return order

    def _analytic_distribution(self):
        """The project's analytic account, if it has one.

        Read off the project rather than searched for by name, so a renamed
        project is still costed.
        """
        self.ensure_one()
        account = self.project_id.account_id
        return {str(account.id): 100.0} if account else {}

    def action_open_purchase_order(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': self.purchase_order_id.id,
            'view_mode': 'form',
        }
