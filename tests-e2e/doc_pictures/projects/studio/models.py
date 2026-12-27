from django.db import models
from django.urls import reverse

from dlux.models import ScopedModel


class Job(ScopedModel):
    STATUSES = [('draft', 'Draft'), ('running', 'Running'), ('review', 'In review'), ('delivered', 'Delivered')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=140)
    client = models.CharField(max_length=120)
    progress = models.PositiveSmallIntegerField(default=0)
    due = models.DateField()
    status = models.CharField(max_length=10, choices=STATUSES, default='running')

    def __str__(self):
        return self.name


class Contract(ScopedModel):
    STATUSES = [('review', 'In review'), ('active', 'Active'), ('expired', 'Expired')]

    number = models.CharField(max_length=20)
    subject = models.CharField(max_length=160)
    party = models.CharField(max_length=120)
    job = models.ForeignKey(Job, on_delete=models.PROTECT)
    date = models.DateField()
    status = models.CharField(max_length=10, choices=STATUSES, default='active')
    pdf_file = models.FileField(upload_to='contracts/', blank=True)

    def __str__(self):
        return f'{self.number} · {self.subject}'

    def window_url(self):
        return reverse('contract_window', args=[self.pk])
