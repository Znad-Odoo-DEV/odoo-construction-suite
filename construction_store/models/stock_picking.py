# -*- coding: utf-8 -*-
"""A transfer says which job it served, and a consumption of materials of the
bill of quantities waits for the site engineer's approval."""
from odoo import api, fields, models
from odoo.fields import Domain
from odoo.exceptions import AccessError, UserError

CONSTRUCTION_APPROVAL_FIELDS = frozenset((
    'construction_engineer_requested_date', 'construction_engineer_approved_by_id',
    'construction_engineer_approved_date', 'construction_engineer_activity_id',
))

GROUP_ENGINEER = 'construction_project.group_project_engineer'
GROUP_MANAGER = 'construction_project.group_project_manager'


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    construction_project_id = fields.Many2one(
        'project.project', string="Construction Project", index=True,
        help="The job this transfer served: the site it was consumed on, or "
             "the store it was received into.",
    )
    # The operations list offers the BOQ items of the picking's project. The
    # project field itself is shown only to project users, and a storekeeper
    # who is not one still has to be offered the right items, so the list
    # reads the project through this field, which carries no group.
    construction_boq_project_id = fields.Many2one(
        related='project_id', string="BOQ Project",
    )
    construction_boq_applies = fields.Boolean(
        string="Charged to the BOQ", compute='_compute_construction_boq_applies',
        help="A consumption, or a return of one: its lines name the BOQ item "
             "the material was used for.",
    )

    @api.depends('picking_type_id.analytic_costs', 'location_id.usage',
                 'location_dest_id.usage')
    def _compute_construction_boq_applies(self):
        for picking in self:
            picking.construction_boq_applies = (
                bool(picking.picking_type_id.analytic_costs)
                and 'production' in (picking.location_id.usage,
                                     picking.location_dest_id.usage))

    def _sanity_check(self, separate_pickings=True):
        # Before the backorder and immediate-transfer wizards, so the
        # storekeeper hears about a missing BOQ item before answering them.
        self.move_ids.filtered(
            lambda m: m.state not in ('done', 'cancel'))._construction_check_boq_line()
        return super()._sanity_check(separate_pickings=separate_pickings)

    # --- the site engineer's approval -------------------------------------------
    # A consumption that issues a material of the project's approved bill of
    # quantities is checked by a Site / Planning Engineer before it leaves the
    # store: he answers for what the bill budgets. Validate does not refuse it
    # (an error would undo the request with everything else); it puts the
    # transfer on the engineers' list and says so. Once an engineer approves,
    # the storekeeper validates as usual. Other consumptions are not held.

    construction_engineer_requested_date = fields.Datetime(
        string="Approval Requested On", copy=False, readonly=True,
        help="When the storekeeper first validated this consumption and it "
             "was sent to the site engineers for approval.",
    )
    construction_engineer_approved_by_id = fields.Many2one(
        'res.users', string="Approved By", copy=False, readonly=True,
        help="The Site / Planning Engineer who approved issuing the materials "
             "of the bill of quantities on this transfer.",
    )
    construction_engineer_approved_date = fields.Datetime(
        string="Approved On", copy=False, readonly=True,
    )
    construction_engineer_activity_id = fields.Many2one(
        'mail.activity', string="Engineer's To-Do", copy=False, readonly=True,
        ondelete='set null',
        help="The To-Do given to the project's site engineer when this "
             "consumption was sent for approval.",
    )
    construction_engineer_approval = fields.Selection(
        [('requested', "Waiting for Engineer"), ('approved', "Approved")],
        string="Engineer Approval", compute='_compute_construction_engineer_approval',
        store=True, index='btree_not_null',
    )
    construction_engineer_approval_needed = fields.Boolean(
        string="Needs Engineer Approval",
        compute='_compute_construction_engineer_approval_needed',
        help="A consumption that issues a material of the project's approved "
             "bill of quantities: a Site / Planning Engineer approves it "
             "before it is validated.",
    )

    @api.depends('construction_engineer_requested_date', 'construction_engineer_approved_date')
    def _compute_construction_engineer_approval(self):
        for picking in self:
            if picking.construction_engineer_approved_date:
                picking.construction_engineer_approval = 'approved'
            elif picking.construction_engineer_requested_date:
                picking.construction_engineer_approval = 'requested'
            else:
                picking.construction_engineer_approval = False

    @api.depends('project_id', 'picking_type_id', 'location_dest_id',
                 'move_ids.product_id', 'move_ids.state',
                 'move_ids.product_uom_qty', 'move_ids.quantity')
    def _compute_construction_engineer_approval_needed(self):
        # The demand counts as well as the quantity, so a transfer waiting for
        # stock already shows it will need the engineer.
        needed = self.move_ids.filtered(
            lambda m: m.state not in ('done', 'cancel')
            and not (m.product_uom.is_zero(m.quantity)
                     and m.product_uom.is_zero(m.product_uom_qty)),
        )._construction_boq_material_moves().picking_id
        for picking in self:
            picking.construction_engineer_approval_needed = picking in needed

    def _construction_engineer_waiting(self):
        """The transfers in self that issue a material of the approved bill
        now (a quantity on the line) and that no engineer has approved."""
        return self.filtered(
            lambda p: not p.construction_engineer_approved_date,
        ).move_ids.filtered(
            lambda m: m.state not in ('done', 'cancel')
            and not m.product_uom.is_zero(m.quantity),
        )._construction_boq_material_moves().picking_id

    def _pre_action_done_hook(self):
        # After the sanity checks (a missing BOQ item is said first) and
        # before the backorder wizard, which would be answered for nothing.
        waiting = self._construction_engineer_waiting()
        if waiting:
            return waiting._construction_request_engineer_approval()
        return super()._pre_action_done_hook()

    def _construction_request_engineer_approval(self):
        # Only who may validate the transfer sends it for approval.
        self.check_access('write')
        # sudo: the approval fields are kept out of ordinary writes (see
        # write()); the first request is the date the engineers' list shows.
        self.filtered(lambda p: not p.construction_engineer_requested_date).sudo().write(
            {'construction_engineer_requested_date': fields.Datetime.now()})
        self._construction_schedule_engineer_todo()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning',
                'title': self.env._("Sent for approval"),
                'message': self.env._(
                    "Sent to the site engineers for approval: %(transfers)s. "
                    "They issue materials of the bill of quantities. Validate "
                    "again once a Site / Planning Engineer has approved.",
                    transfers=", ".join(self.mapped('display_name'))),
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    construction_can_approve = fields.Boolean(
        string="Can Approve", compute='_compute_construction_can_approve',
        search='_search_construction_can_approve',
        help="The user may approve this consumption: the project's site "
             "engineer, its manager, or a user of the project managers.",
    )

    def _construction_may_approve(self, user):
        """Whether user may approve this transfer's consumption: the project's
        site engineer, the project manager, or a Project Manager group user."""
        self.ensure_one()
        if not user.has_group(GROUP_ENGINEER):
            return False
        if user.has_group(GROUP_MANAGER):
            return True
        return user in (self._construction_site_engineer() | self.sudo().project_id.user_id)

    @api.depends_context('uid')
    @api.depends('project_id')
    def _compute_construction_can_approve(self):
        for picking in self:
            picking.construction_can_approve = picking._construction_may_approve(self.env.user)

    def _search_construction_can_approve(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(self.env._("Unsupported search on Can Approve."))
        user = self.env.user
        yes = (operator == '=') == value
        if not user.has_group(GROUP_ENGINEER):
            allowed = Domain.FALSE
        elif user.has_group(GROUP_MANAGER):
            allowed = Domain.TRUE
        else:
            # sudo: the projects an engineer manages.
            Project = self.env['project.project'].sudo()
            allowed = Domain('project_id', 'in',
                             Project.search([('user_id', '=', user.id)]).ids)
        return allowed if yes else ~allowed

    def action_construction_engineer_approve(self):
        """The Approve button of the project's site engineer, its manager or a
        Project Manager."""
        if not self.env.user.has_group(GROUP_ENGINEER):
            raise AccessError(self.env._(
                "Only a Site / Planning Engineer can approve a consumption."))
        self.check_access('read')
        todo = self.filtered(
            lambda p: p.state not in ('done', 'cancel')
            and not p.construction_engineer_approved_date
            and p.construction_engineer_approval_needed)
        if not todo:
            raise UserError(self.env._(
                "There is nothing to approve: the transfer is done, cancelled "
                "or already approved, or it issues no material of the bill of "
                "quantities."))
        for picking in todo:
            if not picking._construction_may_approve(self.env.user):
                site_engineer = picking._construction_site_engineer()
                manager = picking.sudo().project_id.user_id
                raise AccessError(self.env._(
                    "Only the project's site engineer (%(engineer)s), its "
                    "manager (%(manager)s) or a Project Manager can approve "
                    "%(transfer)s.",
                    engineer=site_engineer.name or "-",
                    manager=manager.name or "-",
                    transfer=picking.display_name))
        # sudo: an engineer reads the store's transfers and changes nothing on
        # them but this, his approval. No message is posted.
        todo.sudo().write({
            'construction_engineer_approved_by_id': self.env.user.id,
            'construction_engineer_approved_date': fields.Datetime.now(),
        })
        # Odoo keeps a done activity archived; marking it done would also post
        # "To-Do done" on the transfer, so it is archived without the message.
        todo.sudo().construction_engineer_activity_id.filtered('active').action_archive()
        return True

    # --- the engineer's To-Do -------------------------------------------------
    # Sending a consumption for approval gives the project's site engineer one
    # To-Do on it, so it is on his own list and not only on the engineers'
    # menu. It is made silently: no "assigned to you" mail or inbox notice (the
    # quick-update context of mail.activity). He follows the transfer, as for
    # any activity given to him.

    def _construction_site_engineer(self):
        """Who approves this transfer's consumptions on site: the project
        manager when he is a Site / Planning Engineer, else nobody."""
        self.ensure_one()
        manager = self.sudo().project_id.user_id
        if manager and not manager.share and manager.has_group(GROUP_ENGINEER):
            return manager
        return self.env['res.users']

    def _construction_schedule_engineer_todo(self):
        """One open To-Do per transfer: none is added while the last one is
        still open, nor when the project has no site engineer."""
        for picking in self:
            if picking.sudo().construction_engineer_activity_id.active:
                continue
            engineer = picking._construction_site_engineer()
            if not engineer:
                continue
            activity = picking.with_context(
                mail_activity_quick_update=True,
            ).activity_schedule(
                'mail.mail_activity_data_todo',
                summary=picking.with_context(lang=engineer.lang).env._(
                    "Approve the consumption"),
                user_id=engineer.id,
            )
            picking.sudo().construction_engineer_activity_id = activity

    def action_cancel(self):
        res = super().action_cancel()
        # A cancelled consumption has nothing left to approve: its open To-Do
        # goes, with no message either.
        cancelled = self.sudo().filtered(lambda p: p.state == 'cancel')
        cancelled.construction_engineer_activity_id.filtered('active').unlink()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(
                CONSTRUCTION_APPROVAL_FIELDS & set(vals) for vals in vals_list):
            raise AccessError(self.env._(
                "The engineer's approval is given with the Approve button."))
        return super().create(vals_list)

    def write(self, vals):
        # The approval fields are written by the methods above, as superuser;
        # nobody sets them by hand or through the API.
        if not self.env.su and CONSTRUCTION_APPROVAL_FIELDS & set(vals):
            raise AccessError(self.env._(
                "The engineer's approval is given with the Approve button."))
        return super().write(vals)
