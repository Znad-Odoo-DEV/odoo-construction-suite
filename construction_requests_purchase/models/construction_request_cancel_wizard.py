# -*- coding: utf-8 -*-
"""Cancelling an approved payment certificate takes a reason."""
from markupsafe import Markup

from odoo import fields, models
from odoo.exceptions import UserError


class ConstructionRequestCancelWizard(models.TransientModel):
    _name = 'construction.request.cancel.wizard'
    _description = "Cancel Payment Certificate"

    request_id = fields.Many2one(
        'construction.request', string="Certificate", required=True, readonly=True,
        ondelete='cascade')
    reason = fields.Text(
        string="Reason", required=True,
        help="Why the approved certificate is cancelled. It stays in the "
             "certificate's chatter.")

    def action_confirm(self):
        self.ensure_one()
        request = self.request_id
        if request.type_code != 'SPC' or request.state != 'approved':
            raise UserError(self.env._(
                "%s is not an approved payment certificate.",
                request.display_name))
        if not request._construction_may_approve_over_claimed():
            raise UserError(self.env._(
                "Only the project's manager or a subcontracts administrator "
                "can cancel the approved certificate %s.",
                request.display_name))
        reason = (self.reason or '').strip()
        if not reason:
            raise UserError(self.env._("Say why the certificate is cancelled."))
        request.message_post(body=Markup("<p>%s</p>") % self.env._(
            "Cancelled by %(user)s: %(reason)s",
            user=self.env.user.name, reason=reason))
        request.action_cancel()
        return {'type': 'ir.actions.act_window_close'}
