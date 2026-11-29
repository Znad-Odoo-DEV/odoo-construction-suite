# -*- coding: utf-8 -*-
"""Every approved certificate keeps the money it was approved at.

From this version approving a certificate locks its figures (Figures as
Certified). The certificates approved before it were not locked, so any edit
of their contract's terms - an advance typed in, a rate corrected - would
work them out again and set them apart from the bill posted from them. They
are locked here, before the module loads and anything can recompute them.

Raw SQL, on purpose: the lock is how the figures already stand, not an edit,
so it writes no chatter and leaves write_date as it was. Safe to run twice.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("ALTER TABLE construction_request "
               "ADD COLUMN IF NOT EXISTS certificate_locked boolean")
    cr.execute("""
        UPDATE construction_request r
           SET certificate_locked = TRUE
          FROM construction_request_type t
         WHERE t.id = r.request_type_id
           AND t.code = 'SPC'
           AND r.state = 'approved'
           AND r.certificate_locked IS NOT TRUE
    """)
    _logger.info("Approved certificates locked at their figures: %s",
                 cr.rowcount)
