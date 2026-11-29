# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.exceptions import UserError

from ..models.construction_request_advance_form import ADVANCE_FORM_REPORT


class ConstructionAdvanceFormWizard(models.TransientModel):
    """The window Submit opens on a draft advance request with no signed form.

    First the form to download and print; once it is downloaded, the place to
    upload the copy the employee signed. Attaching it submits the request.
    Closing the window leaves the request a draft, and the signed copy can be
    attached on the request itself later.
    """
    _name = 'construction.advance.form.wizard'
    _description = "Advance Request Signed Form"

    request_id = fields.Many2one(
        'construction.request', string="Request", required=True, readonly=True,
        ondelete='cascade')
    employee_id = fields.Many2one(
        related='request_id.employee_id', string="Employee")
    form_downloaded = fields.Boolean(string="Form Downloaded", readonly=True)
    signed_form = fields.Binary(string="Signed Form (PDF)")
    signed_form_filename = fields.Char(string="Signed Form Filename")

    def action_download_form(self):
        self.ensure_one()
        self.form_downloaded = True
        # config=False: the form draws its own header, so an administrator
        # whose company has no document layout yet is not sent to set one up
        # instead of getting the form.
        return self.env.ref(ADVANCE_FORM_REPORT).report_action(
            self.request_id, config=False)

    def action_attach_and_submit(self):
        self.ensure_one()
        request = self.request_id
        if not self.signed_form:
            raise UserError(self.env._(
                "Upload the request form signed by %s first.",
                request.employee_id.name or self.env._("the employee")))
        request.write({
            'signed_advance_form': self.signed_form,
            'signed_advance_form_filename': (
                self.signed_form_filename
                or "%s - signed request form.pdf" % (
                    request.employee_id.name or request.display_name)),
        })
        if request.state == 'draft':
            request.action_submit()
        return {'type': 'ir.actions.act_window_close'}
