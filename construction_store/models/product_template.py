# -*- coding: utf-8 -*-
"""Put the real unit on a product that was created on Units.

Every stocked product was made on Units, although it was counted in rolls,
bags or drums: "40" of cement was always forty bags. Odoo will not change the
unit of a product that is on a posted entry, and converting would be wrong
anyway - the quantities are already in the real unit. Only the label is
wrong, so only the label changes: every row that carries the product with the
old Units gets the new unit instead, and no quantity is touched.

A product with any row in another unit is left alone. Its history then mixes
two units, and relabelling Units under it would turn a right conversion into
a wrong one; somebody has to look at it.

SQL rather than the ORM, on purpose: the ORM refuses exactly this write, and
a relabel must not leave a trace in the chatter or a new write date on
documents that were posted a year ago.
"""
import logging
from collections import defaultdict

from odoo import api, models
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

OLD_UOM_NAME = 'Units'


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    @api.model
    def _construction_uom_columns(self):
        """Every stored many2one to uom.uom on a table that also stores the
        product, as (table, uom column, product column, template column)."""
        fields_data = self.env['ir.model.fields'].sudo().search_read(
            [('ttype', '=', 'many2one'), ('relation', '=', 'uom.uom'),
             ('store', '=', True)],
            ['model', 'name'])
        columns = []
        for data in fields_data:
            if data['model'] not in self.env or data['model'] == 'product.template':
                continue
            model = self.env[data['model']]
            if not model._auto or model._abstract or model._transient:
                continue
            field = model._fields.get(data['name'])
            if not field or not field.store or field.inherited or not field.column_type:
                continue
            links = {}
            for link, comodel in (('product_id', 'product.product'),
                                  ('product_tmpl_id', 'product.template')):
                link_field = model._fields.get(link)
                if (link_field and link_field.type == 'many2one'
                        and link_field.comodel_name == comodel
                        and link_field.store and not link_field.inherited):
                    links[link] = True
            if not links:
                continue
            columns.append((model._table, field.name,
                            'product_id' if 'product_id' in links else None,
                            'product_tmpl_id' if 'product_tmpl_id' in links else None))
        return sorted(columns)

    @staticmethod
    def _construction_rows_where(product_col, template_col, variant_ids, template_ids):
        clauses = []
        if product_col:
            clauses.append(SQL("%s = ANY(%s)", SQL.identifier(product_col),
                               list(variant_ids)))
        if template_col:
            clauses.append(SQL("%s = ANY(%s)", SQL.identifier(template_col),
                               list(template_ids)))
        return SQL("(%s)", SQL(" OR ").join(clauses))

    @api.model
    def _construction_relabel_uom(self, rows):
        """Relabel the unit of the products in ``rows``, never a quantity.

        :param rows: dicts with ``template_id``, ``name`` and ``uom_name``
        :return: dict with ``relabelled`` (template ids), ``skipped``
            ({template id: reason}) and ``counts`` ({"table.column": rows})
        """
        result = {'relabelled': [], 'skipped': {}, 'counts': defaultdict(int)}
        if not rows:
            return result
        self.env.flush_all()
        Template = self.with_context(active_test=False, lang='en_US')

        def skip(template_id, reason):
            result['skipped'][template_id] = reason
            _logger.warning("construction_store uom relabel: template %s skipped - %s",
                            template_id, reason)

        # 1. The product is the one the list names, and it is still on Units.
        wanted = {}
        for row in rows:
            template_id = int(row['template_id'])
            wanted[template_id] = ((row.get('name') or '').strip(),
                                   (row.get('uom_name') or '').strip())
        templates = Template.browse(list(wanted)).exists()
        found = {template.id: template for template in templates}
        candidates = {}
        for template_id, (name, uom_name) in wanted.items():
            template = found.get(template_id)
            if not template:
                skip(template_id, "no such product")
                continue
            if (template.name or '').strip() != name:
                skip(template_id, "named %r, not %r" % (template.name, name))
                continue
            current = template.uom_id.name
            if current != OLD_UOM_NAME:
                skip(template_id, "already on %s" % current if current == uom_name
                     else "on %s, not on %s" % (current, OLD_UOM_NAME))
                continue
            if not uom_name or uom_name == OLD_UOM_NAME:
                skip(template_id, "no unit to put on it")
                continue
            if template.uom_ids:
                skip(template_id, "has packagings %s" % ", ".join(
                    template.uom_ids.mapped('name')))
                continue
            candidates[template_id] = template
        if not candidates:
            return result

        # 2. Nothing of it is in any other unit: one query per column.
        variants = Template.browse(list(candidates)).product_variant_ids
        variant_template = {variant.id: variant.product_tmpl_id.id for variant in variants}
        old_uom_of = {tid: template.uom_id.id for tid, template in candidates.items()}
        columns = self._construction_uom_columns()
        others = defaultdict(set)
        for table, uom_col, product_col, template_col in columns:
            select = [SQL.identifier(uom_col)]
            select.append(SQL.identifier(product_col) if product_col else SQL("NULL"))
            select.append(SQL.identifier(template_col) if template_col else SQL("NULL"))
            self.env.cr.execute(SQL(
                "SELECT DISTINCT %s FROM %s WHERE %s IS NOT NULL AND %s",
                SQL(", ").join(select), SQL.identifier(table),
                SQL.identifier(uom_col),
                self._construction_rows_where(product_col, template_col,
                                     variant_template, candidates)))
            for uom_id, variant_id, template_id in self.env.cr.fetchall():
                template_id = variant_template.get(variant_id) or template_id
                if template_id in candidates and uom_id != old_uom_of[template_id]:
                    others[template_id].add((table, uom_id))
        if others:
            uom_names = dict(
                (uom.id, uom.name) for uom in self.env['uom.uom'].with_context(
                    active_test=False, lang='en_US').browse(
                        {uom_id for pairs in others.values() for _t, uom_id in pairs}))
            for template_id, pairs in others.items():
                skip(template_id, "has rows in another unit: %s" % ", ".join(
                    sorted("%s (%s)" % (table, uom_names.get(uom_id, uom_id))
                           for table, uom_id in pairs)))
                del candidates[template_id]
        if not candidates:
            return result

        # 3. The new unit, found by name or made standalone.
        targets = {}
        for template_id in candidates:
            uom_name = wanted[template_id][1]
            if uom_name not in targets:
                targets[uom_name] = self._construction_uom_by_name(uom_name)

        # 4. Relabel, grouped by (old unit, new unit): one UPDATE per column.
        groups = defaultdict(list)
        for template_id in candidates:
            groups[(old_uom_of[template_id],
                    targets[wanted[template_id][1]].id)].append(template_id)
        for (old_id, new_id), template_ids in groups.items():
            group_variants = [vid for vid, tid in variant_template.items()
                              if tid in template_ids]
            for table, uom_col, product_col, template_col in columns:
                self.env.cr.execute(SQL(
                    "UPDATE %s SET %s = %s WHERE %s = %s AND %s",
                    SQL.identifier(table), SQL.identifier(uom_col), new_id,
                    SQL.identifier(uom_col), old_id,
                    self._construction_rows_where(product_col, template_col,
                                         group_variants, template_ids)))
                if self.env.cr.rowcount:
                    result['counts']['%s.%s' % (table, uom_col)] += self.env.cr.rowcount
            self.env.cr.execute(SQL(
                "UPDATE product_template SET uom_id = %s "
                "WHERE uom_id = %s AND id = ANY(%s)",
                new_id, old_id, template_ids))
            result['counts']['product_template.uom_id'] += self.env.cr.rowcount
            result['relabelled'].extend(template_ids)
        self.env.invalidate_all()

        for template_id in sorted(result['relabelled']):
            _logger.info("construction_store uom relabel: template %s %r now on %s",
                         template_id, wanted[template_id][0], wanted[template_id][1])
        for column, count in sorted(result['counts'].items()):
            _logger.info("construction_store uom relabel: %s - %s row(s)", column, count)
        _logger.info("construction_store uom relabel: %s product(s) relabelled, %s skipped",
                     len(result['relabelled']), len(result['skipped']))
        return result

    @api.model
    def _construction_uom_by_name(self, uom_name):
        """The unit called ``uom_name``, an active one first. Units have no
        categories in Odoo 19: a missing one is made on its own."""
        Uom = self.env['uom.uom'].with_context(active_test=False, lang='en_US')
        uom = Uom.search([('name', '=', uom_name)], order='active desc, id', limit=1)
        if not uom:
            uom = Uom.create({'name': uom_name, 'relative_factor': 1.0,
                              'relative_uom_id': False})
            _logger.info("construction_store uom relabel: unit %r created (id %s)",
                         uom_name, uom.id)
        elif not uom.active:
            uom.active = True
            _logger.info("construction_store uom relabel: archived unit %r restored (id %s)",
                         uom_name, uom.id)
        self.env.flush_all()
        return uom
