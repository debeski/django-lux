from django.db import models

from dlux.models import ScopedModel


class Course(ScopedModel):
    STATUSES = [('open', 'Open'), ('running', 'Running'), ('passed', 'Finished')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=140)
    teacher = models.CharField(max_length=120)
    seats = models.PositiveSmallIntegerField()
    starts = models.DateField()
    status = models.CharField(max_length=10, choices=STATUSES, default='open')

    def __str__(self):
        return self.name


class Student(ScopedModel):
    STATUSES = [('pending', 'Pending'), ('enrolled', 'Enrolled'), ('finished', 'Finished')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    course = models.ForeignKey(Course, on_delete=models.PROTECT)
    joined = models.DateField()
    status = models.CharField(max_length=10, choices=STATUSES, default='enrolled')

    def __str__(self):
        return self.name
