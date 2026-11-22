# -*- coding: utf-8 -*-
import base64
import re

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_split
from odoo.tools.mimetypes import guess_mimetype

# The employee's photo as the template writes it and as the editor shows it:
# a link into this database, which only somebody logged in can follow. The
# rendering makes it absolute, so the host is optional here.
_PHOTO_LINK = (r'''src=(["'])(?:https?://[^"'/]+)?/web/image/hr\.employee(?:\.public)?/(\d+)/'''
               r'''(?:image|avatar)_\d+[^"']*\1''')
_PHOTO_SRC = re.compile(_PHOTO_LINK)
_PHOTO_TAG = re.compile(r'<img\b[^>]*?' + _PHOTO_LINK + r'[^>]*>')


class ConstructionLeaveApprovalEmail(models.TransientModel):
    """The email a first approval sends, shown before it goes.

    Approve on a leave whose type has a template opens this instead of
    approving. It comes filled in from the template - the employee, the
    dates, the photo - and every part of it can be changed. Send does two
    things as one: the request is approved, and the email leaves. Closing the
    window does neither.

    Its own window rather than Odoo's composer, because the composer has no
    Cc: it turns every address into a recipient of the same kind, and the
    managers are to be copied, not written to.
    """
    _name = 'construction.leave.approval.email'
    _description = "Leave approval: the email that goes with it"

    leave_id = fields.Many2one('hr.leave', string="Time Off", required=True,
                               readonly=True, ondelete='cascade')
    # Which approval the email goes with: the first, to HR, or the second,
    # to accounts. Fixed when the window opens - the request's state at that
    # moment - so a request moved on by somebody else meanwhile is refused at
    # Send instead of being approved one step further than was meant.
    stage = fields.Selection([('first', "First Approval"), ('second', "Second Approval")],
                             readonly=True, default='first')
    email_from = fields.Char(string="From", readonly=True)
    email_to = fields.Char(string="To")
    email_cc = fields.Char(string="Cc")
    subject = fields.Char(string="Subject")
    body = fields.Html(string="Contents", sanitize='email_outgoing')
    attachment_ids = fields.Many2many('ir.attachment', string="Attachments")

    # ------------------------------------------------------------------
    # filled in from the template
    # ------------------------------------------------------------------
    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        leave = self.env['hr.leave'].browse(values.get('leave_id'))
        if leave:
            values['stage'] = 'second' if leave.state == 'validate1' else 'first'
            values.update(self._construction_rendered(leave))
        return values

    @api.model
    def _construction_rendered(self, leave):
        """The template of this leave's type, rendered for this leave.

        As the system: the email names the employee's number, which is behind
        the HR group, and an approver who is somebody's manager and nothing
        else must still be able to open the window. It is the approver who
        reads it, about an employee whose leave is theirs to approve. In
        English whatever the approver's language, because the office reads
        English.
        """
        values = {'email_from': self.env.user.email_formatted or ''}
        template = leave._construction_approval_template()
        if not template:
            return values
        template = template.sudo()
        for name, field in (('subject', 'subject'), ('email_to', 'email_to'),
                            ('email_cc', 'email_cc'), ('body', 'body_html')):
            rendered = template._render_field(field, leave.ids, set_lang='en_US')
            values[name] = rendered.get(leave.id) or False
        return values

    # ------------------------------------------------------------------
    # sent, and approved
    # ------------------------------------------------------------------
    def _construction_addresses(self, text, label):
        """The addresses written in ``text``, or a refusal naming the line."""
        text = (text or '').strip()
        if not text:
            return []
        found = email_split(text)
        written = [part for part in re.split(r'[,;]+', text) if part.strip()]
        if len(found) != len(written):
            raise UserError(self.env._(
                "%(label)s: \"%(text)s\" is not a list of email addresses "
                "separated by commas.", label=label, text=text))
        return found

    def _construction_body_for_the_post(self, leave):
        """The body, with the photo made into something a mail client can show.

        The link the editor shows is into this database and needs a login.
        The photo is copied into an attachment of the leave with a token of
        its own, and the link is pointed at that: it opens for whoever holds
        the email, and for nobody who does not.
        """
        Attachment = self.env['ir.attachment'].sudo()
        body = self.body or ''
        match = _PHOTO_SRC.search(body)
        if not match:
            return body, Attachment
        employee = self.env['hr.employee'].sudo().browse(int(match.group(2))).exists()
        image = employee.image_128 if employee else False
        if not image:
            # No photo of their own: what the editor showed was the initials
            # Odoo draws, an SVG, which mail clients do not display. The
            # picture is taken out rather than sent as a broken frame.
            return _PHOTO_TAG.sub('', body), Attachment
        mimetype = guess_mimetype(base64.b64decode(image), default='image/png')
        photo = Attachment.create({
            'name': "employee-photo.%s" % mimetype.split('/')[-1],
            'datas': image,
            'mimetype': mimetype,
            'res_model': 'hr.leave',
            'res_id': leave.id,
        })
        photo.generate_access_token()
        link = 'src="/web/image/%s?access_token=%s"' % (photo.id, photo.access_token)
        return _PHOTO_SRC.sub(link, body), photo

    def _construction_approve(self):
        """The approval this window was opened for, and no other."""
        leave = self.leave_id
        if self.stage == 'second':
            return leave._construction_validate_after_email()
        return leave._construction_approve_after_email()

    def action_send(self):
        self.ensure_one()
        leave = self.leave_id
        sender = self.env.user
        if not sender.email:
            raise UserError(self.env._(
                "Your user has no email address, and the email is sent from "
                "it. Set it under Preferences, then send again."))
        to = self._construction_addresses(self.email_to, self.env._("To"))
        cc = self._construction_addresses(self.email_cc, self.env._("Cc"))
        if not to:
            raise UserError(self.env._("The email has nobody in To."))
        if not (self.subject or '').strip():
            raise UserError(self.env._("The email has no subject."))
        if self.stage == 'second':
            leave._construction_check_hr_confirmation_filled()

        # Approved first. A request that cannot be approved - no right to,
        # already approved by somebody else while this window was open - is
        # refused here, before anything has been written or sent.
        self._construction_approve()

        body, photo = self._construction_body_for_the_post(leave)
        files = self.attachment_ids.sudo()
        files.write({'res_model': 'hr.leave', 'res_id': leave.id})

        # What was sent, kept on the request itself.
        header = Markup('<p><strong>%s</strong><br/>%s %s<br/>%s %s</p>') % (
            self.env._("Email sent on approval"),
            self.env._("To:"), ', '.join(to),
            self.env._("Cc:"), ', '.join(cc) or '-')
        leave.message_post(
            body=header + Markup(body),
            subject=self.subject,
            message_type='comment',
            subtype_xmlid='mail.mt_note',
            attachment_ids=(photo + files).ids,
        )

        # The email itself, to the addresses as written: a real To and a real
        # Cc. Not tied to the request's thread - the note above is the record
        # of it, and a second copy in the chatter would only be noise.
        mail = self.env['mail.mail'].sudo().create({
            'subject': self.subject,
            'body_html': body,
            'email_from': sender.email_formatted,
            'reply_to': sender.email_formatted,
            'email_to': ', '.join(to),
            'email_cc': ', '.join(cc),
            'attachment_ids': [(4, file.id) for file in files],
            'auto_delete': True,
        })
        # Raised, not swallowed: an email that did not leave must not leave
        # the request approved as if it had. The whole of this is undone.
        mail.send(raise_exception=True)
        return {'type': 'ir.actions.act_window_close'}

    def action_approve_without_email(self):
        """The same approval, and no email.

        The approver's call, taken in the same window: a leave the office
        already knows about, a re-approval, a request that was talked through
        in person. The history says it was done this way, so nobody looks for
        an email that was never meant to exist.
        """
        self.ensure_one()
        leave = self.leave_id
        self._construction_approve()
        leave.message_post(
            body=self.env._("Approved without the email to accounts.") if self.stage == 'second'
            else self.env._("Approved without the email to HR."),
            message_type='comment',
            subtype_xmlid='mail.mt_note',
        )
        return {'type': 'ir.actions.act_window_close'}
