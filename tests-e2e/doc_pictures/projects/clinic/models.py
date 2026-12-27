from django.db import models

from dlux.models import ScopedModel


class Doctor(ScopedModel):
    KINDS = [('general', 'General'), ('dental', 'Dental'), ('eyes', 'Eyes'), ('children', 'Children')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=KINDS, default='general')
    room = models.PositiveSmallIntegerField()

    def __str__(self):
        return self.name


class Patient(ScopedModel):
    KINDS = [('adult', 'Adult'), ('child', 'Child')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=KINDS, default='adult')
    born = models.PositiveSmallIntegerField()

    def __str__(self):
        return self.name


class Appointment(ScopedModel):
    STATUSES = [('waiting', 'Waiting'), ('confirmed', 'Confirmed'), ('arrived', 'Arrived'), ('missed', 'Missed')]

    number = models.CharField(max_length=20)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT)
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT)
    date = models.DateField()
    time = models.CharField(max_length=5)
    status = models.CharField(max_length=10, choices=STATUSES, default='waiting')

    def __str__(self):
        return self.number
