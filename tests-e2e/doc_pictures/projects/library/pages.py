from ..common import Page, urls_for
from .models import Book, Loan, Member

PAGES = [
    Page(Book, 'bi-book', ('code', 'title', 'author', 'category', 'year', 'copies', 'status'),
         ('title', 'author', 'code'), ('category', 'author'), order='code'),
    Page(Loan, 'bi-arrow-left-right', ('number', 'book', 'member', 'due', 'status'),
         ('number', 'book__title', 'member__name'), ('member',)),
    Page(Member, 'bi-people', ('number', 'name', 'kind', 'email', 'joined'),
         ('name', 'number', 'email'), ('joined',), tab='kind'),
]
urlpatterns = urls_for(PAGES, [
    ('bi-book', 'models_book', 'books', Book.objects.count),
    ('bi-people', 'models_member', 'members', Member.objects.count),
    ('bi-arrow-left-right', 'home_open', 'loans', lambda: Loan.objects.filter(status='open').count()),
    ('bi-alarm', 'home_overdue', 'loans', lambda: Loan.objects.filter(status='overdue').count()),
], lambda: [(loan.book.title, loan.member.name, loan.due.isoformat())
            for loan in Loan.objects.filter(status='open').select_related('book', 'member').order_by('due', 'number')[:6]])
