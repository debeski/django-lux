"""The order of rows does not tell about a column that the code hides."""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.test import RequestFactory, TestCase

from dlux.tables import DluxTable
from dlux.tests.test_table_columns import _TableColumnTestSupport

User = get_user_model()
BY_EMAIL = ['mona', 'sami', 'adam']


class PeopleTable(DluxTable):
    class Meta:
        model = User
        fields = ('username', 'email')
        order_by = 'username'


class DeclaredHidden(PeopleTable):
    email = tables.Column(visible=False)

    class Meta(PeopleTable.Meta):
        pass


class HiddenInInit(PeopleTable):
    class Meta(PeopleTable.Meta):
        pass

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.columns.hide('email')


class HiddenAtRender(PeopleTable):
    class Meta(PeopleTable.Meta):
        pass

    def before_render(self, request):
        self.columns.hide('email')


class ShownAtRender(DeclaredHidden):
    class Meta(DeclaredHidden.Meta):
        pass

    def before_render(self, request):
        self.columns.show('email')


class HiddenColumnOrderTests(_TableColumnTestSupport, TestCase):
    @classmethod
    def setUpTestData(cls):
        for name, email in (('adam', 'c@example.org'), ('mona', 'a@example.org'), ('sami', 'b@example.org')):
            User.objects.create(username=name, email=email)

    def request(self, **query):
        request = RequestFactory().get('/', query)
        request.session, request.user = {}, AnonymousUser()
        return request

    def rows(self, table):
        return [getattr(row, 'username', None) or row['username'] for row in table.data]

    def drawn(self, table):
        """The names in the order in which the page shows them."""
        html = Template('{% load django_tables2 %}{% render_table table %}').render(
            Context({'table': table, 'request': table.request}))
        body = html[html.index('<tbody'):]
        return sorted((name for name in BY_EMAIL if name in body), key=body.index)

    def test_the_address_does_not_sort_by_a_column_declared_hidden(self):
        for sort in ('email', '-email'):
            table = DeclaredHidden(User.objects.all(), request=self.request(sort=sort))
            self.assertEqual(self.rows(table), ['adam', 'mona', 'sami'])
            self.assertEqual(tuple(table.order_by), ('username',))

    def test_the_other_columns_of_the_address_still_count(self):
        request = RequestFactory().get('/?sort=email&sort=-username')
        request.session, request.user = {}, AnonymousUser()
        table = DeclaredHidden(User.objects.all(), request=request)
        self.assertEqual(self.rows(table), ['sami', 'mona', 'adam'])
        self.assertEqual(table.request.GET.getlist('sort'), ['email', '-username'])

    def test_a_column_hidden_after_the_rows_were_sorted(self):
        for sort in ('email', '-email'):
            table = HiddenInInit(User.objects.all(), request=self.request(sort=sort))
            self.assertEqual(self.rows(table), ['adam', 'mona', 'sami'])
            self.assertEqual(self.drawn(table), ['adam', 'mona', 'sami'])
            table = PeopleTable(User.objects.all(), request=self.request(sort=sort))
            table.columns.hide('email')
            self.assertEqual(self.drawn(table), ['adam', 'mona', 'sami'])

    def test_a_column_hidden_when_the_table_is_drawn(self):
        table = HiddenAtRender(User.objects.all(), request=self.request(sort='email'))
        self.assertEqual(self.drawn(table), ['adam', 'mona', 'sami'])

    def test_the_pages_are_cut_again(self):
        table = PeopleTable(User.objects.all(), request=self.request())
        tables.RequestConfig(self.request(sort='email', page='2', per_page='10'), paginate={'per_page': 10}).configure(table)
        table.paginate(page=1, per_page=10)
        self.assertEqual([row.record.username for row in table.page.object_list], BY_EMAIL)
        table.columns.hide('email')
        self.assertEqual([row.record.username for row in table.page.object_list], ['adam', 'mona', 'sami'])

    def test_a_second_configuration_by_the_view(self):
        request = self.request(sort='email')
        table = PeopleTable(User.objects.all(), request=request)
        tables.RequestConfig(request, paginate=False).configure(table)
        self.assertEqual(self.rows(table), BY_EMAIL)
        table.columns.hide('email')
        self.assertEqual(self.rows(table), ['adam', 'mona', 'sami'])

    def test_a_column_shown_when_the_table_is_drawn_sorts(self):
        table = ShownAtRender(User.objects.all(), request=self.request(sort='email'))
        self.assertEqual(self.drawn(table), BY_EMAIL)

    def test_rows_in_a_list(self):
        people = [{'username': user.username, 'email': user.email} for user in User.objects.order_by('-username')]
        table = PeopleTable(people, request=self.request(sort='email'), order_by=())
        self.assertEqual(self.rows(table), BY_EMAIL)
        table.columns.hide('email')
        self.assertEqual(self.rows(table), ['sami', 'mona', 'adam'])

    def test_the_code_itself_may_sort_by_it(self):
        table = DeclaredHidden(User.objects.all(), request=self.request())
        table.order_by = 'email'
        self.assertEqual(self.rows(table), BY_EMAIL)
        table = PeopleTable(User.objects.all(), request=self.request(sort='-username'))
        table.order_by = 'email'
        table.columns.hide('email')
        self.assertEqual(self.rows(table), BY_EMAIL)

    def test_a_shown_column_may_go_by_a_hidden_one(self):
        class Linked(DeclaredHidden):
            username = tables.Column(order_by='email')

            class Meta(DeclaredHidden.Meta):
                order_by = None

        table = Linked(User.objects.all(), request=self.request(sort='username'))
        self.assertEqual(self.rows(table), BY_EMAIL)

    def test_a_column_the_administrator_put_away_still_sorts(self):
        self.configure({'hidden': ['email']})
        table = PeopleTable(User.objects.all(), request=self.request(sort='email'))
        self.assertFalse(table.columns['email'].visible)
        self.assertEqual(self.rows(table), BY_EMAIL)
        table.columns.hide('email')
        self.assertEqual(self.rows(table), ['adam', 'mona', 'sami'])

    def test_a_column_the_person_put_away_still_sorts(self):
        from dlux.utils.user_table_columns import PREFERENCE_KEY, personal_table_key

        user = User.objects.get(username='mona')
        request = self.request(sort='email')
        request.user = user
        key = personal_table_key(PeopleTable(User.objects.none()))
        user.profile.preferences = {PREFERENCE_KEY: {key: {'hidden': ['email']}}}
        user.profile.save()
        table = PeopleTable(User.objects.filter(username__in=BY_EMAIL), request=request)
        self.assertFalse(table.columns['email'].visible)
        self.assertEqual(self.rows(table), BY_EMAIL)

    def test_the_sorting_of_the_administrator(self):
        self.configure({'sorting': ['email']})
        self.assertEqual(self.rows(PeopleTable(User.objects.all(), request=self.request())), BY_EMAIL)
        self.assertEqual(self.drawn(HiddenAtRender(User.objects.all(), request=self.request())),
                         ['adam', 'mona', 'sami'])
        self.assertEqual(self.rows(HiddenInInit(User.objects.all(), request=self.request(sort='-username'))),
                         ['sami', 'mona', 'adam'])
