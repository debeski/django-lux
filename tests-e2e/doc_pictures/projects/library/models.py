from django.db import models

from dlux.models import ScopedModel


class Category(ScopedModel):
    is_section = True
    name = models.CharField(max_length=80)

    def __str__(self):
        return self.name


class Book(ScopedModel):
    STATUSES = [('available', 'Available'), ('on_loan', 'On loan'), ('reserved', 'Reserved'), ('repair', 'In repair')]

    code = models.CharField(max_length=20)
    title = models.CharField(max_length=160)
    author = models.CharField(max_length=120)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    year = models.PositiveSmallIntegerField()
    copies = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=12, choices=STATUSES, default='available')

    def __str__(self):
        return self.title


class Member(ScopedModel):
    KINDS = [('adult', 'Adult'), ('student', 'Student'), ('child', 'Child')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=KINDS, default='adult')
    email = models.EmailField(blank=True)
    joined = models.DateField()

    def __str__(self):
        return self.name


class Loan(ScopedModel):
    STATUSES = [('open', 'Open'), ('overdue', 'Overdue'), ('returned', 'Returned')]

    number = models.CharField(max_length=20)
    book = models.ForeignKey(Book, on_delete=models.PROTECT)
    member = models.ForeignKey(Member, on_delete=models.PROTECT)
    due = models.DateField()
    status = models.CharField(max_length=10, choices=STATUSES, default='open')

    def __str__(self):
        return self.number
