from lxml import etree

from odoo.tests import TransactionCase, tagged

# The share done is stored as a percent (0 to 100). The "percentage" widget
# reads a ratio (0 to 1) and multiplies it by a hundred, so 27.27 showed as
# 2727.27%.
PERCENT_FIELDS = {'percent_complete', 'construction_percent_complete'}
MODELS = ('project.project', 'construction.programme', 'construction.programme.activity',
          'construction.progress.period', 'construction.progress.line')


@tagged('post_install', '-at_install')
class TestPercentWidgets(TransactionCase):

    def test_percent_fields_are_not_drawn_as_ratios(self):
        for model in MODELS:
            views = self.env[model].get_views(
                [(False, 'list'), (False, 'form')])['views']
            for view_type, view in views.items():
                arch = etree.fromstring(view['arch'])
                for node in arch.iter('field'):
                    if node.get('name') in PERCENT_FIELDS:
                        self.assertNotEqual(
                            node.get('widget'), 'percentage',
                            "%s %s view draws %s as a ratio"
                            % (model, view_type, node.get('name')))
