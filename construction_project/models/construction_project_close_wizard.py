# -*- coding: utf-8 -*-
"""Closing a job with something still open: the reason, kept on the job."""
from markupsafe import escape

from odoo import api, fields, models
from odoo.exceptions import UserError


class ConstructionProjectCloseWizard(models.TransientModel):
    _name = 'construction.project.close.wizard'
    _description = "Close a Project with Items Still Open"

    project_id = fields.Many2one(
        'project.project', string="Project", required=True, readonly=True,
        ondelete='cascade')
    blockers = fields.Text(
        string="Still Open", compute='_compute_blockers')
    reason = fields.Text(
        string="Reason", required=True,
        help="Why the job is closed with these still open. It is written in "
             "the job's chatter.")

    @api.depends('project_id')
    def _compute_blockers(self):
        for wizard in self:
            wizard.blockers = "\n".join(
                "- %s" % reason
                for reason in wizard.project_id._construction_close_blockers()
            ) if wizard.project_id else False

    def action_confirm(self):
        self.ensure_one()
        project = self.project_id
        project._construction_check_closeout_rights()
        if project.construction_date_closed:
            raise UserError(self.env._(
                "%s is already closed.", project.display_name))
        reason = (self.reason or "").strip()
        if not reason:
            raise UserError(self.env._(
                "Give the reason to close the project with items still "
                "open."))
        reasons = project._construction_close_blockers()
        project.sudo().write({
            'construction_date_closed': fields.Date.context_today(self)})
        if reasons:
            project.sudo().message_post(
                body=escape(self.env._(
                    "Closed by %(user)s with these still open: %(reasons)s. "
                    "Reason: %(reason)s",
                    user=self.env.user.name,
                    reasons="; ".join(reasons), reason=reason)),
                author_id=self.env.user.partner_id.id,
                message_type='comment', subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.act_window_close'}
